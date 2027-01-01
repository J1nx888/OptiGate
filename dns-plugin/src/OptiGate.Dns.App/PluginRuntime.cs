using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;

namespace OptiGate.Dns.App;

/// <summary>
/// The plugin's running parts for one policy directory: the policy store, the event spool, the status writer, the
/// counters and the traffic counts, plus the response factory, the answer steps and Technitium's log. Started together, disposed together.
/// </summary>
internal sealed class PluginRuntime : IDisposable
{
    readonly IDnsServer _server;
    readonly StatusWriter _status;

    PluginRuntime(
        IDnsServer server,
        string policyDirectory,
        TimeProvider clock,
        ServerLog log,
        ResponseFactory responses,
        PolicyStore policies,
        EventSpool events,
        PluginCounters counters,
        TrafficCounts traffic,
        StatusWriter status,
        AnswerPipeline answers)
    {
        _server = server;
        _status = status;
        PolicyDirectory = policyDirectory;
        Clock = clock;
        Log = log;
        Responses = responses;
        Policies = policies;
        Events = events;
        Counters = counters;
        Traffic = traffic;
        Answers = answers;
    }

    public string PolicyDirectory { get; }

    public TimeProvider Clock { get; }

    public ServerLog Log { get; }

    public ResponseFactory Responses { get; }

    public PolicyStore Policies { get; }

    public EventSpool Events { get; }

    public PluginCounters Counters { get; }

    /// <summary>The Report's per-hour, per-device counts (counts/; internal #145).</summary>
    public TrafficCounts Traffic { get; }

    /// <summary>The answer steps App.PostProcessAsync runs (docs/backend/dns-plugin.md, "Answer steps").</summary>
    public AnswerPipeline Answers { get; }

    /// <summary>Loads policy.json before returning (Technitium opens its listeners only after InitializeAsync).</summary>
    public static PluginRuntime Start(IDnsServer server, string policyDirectory, string pluginVersion)
    {
        TimeProvider clock = TimeProvider.System;
        ServerLog log = new(server, clock);
        PluginCounters counters = new();
        BackupLookup backup = new(new BackupUpstream(server), counters);
        // Built before anything starts: if it throws, no timer is left running for a runtime nobody holds.
        ResponseFactory responses = new(server, backup);
        PolicyStore policies = new(policyDirectory, clock, log);
        EventSpool events = new(Path.Combine(policyDirectory, EventSpool.DirectoryName), clock, log);
        TrafficCounts traffic = new(Path.Combine(policyDirectory, TrafficCounts.DirectoryName), clock, log);
        StatusWriter status = new(policyDirectory, policies, counters, events, pluginVersion, clock, log);

        // In the order docs/backend/dns-plugin.md gives under "Answer steps".
        AnswerPipeline answers = new(new BackupStep(backup, responses, events, counters, traffic, clock), new IAnswerStep[]
        {
            new FilterListAddressStep(responses, events, counters, traffic, clock),
            new AaaaFilterStep(server, responses, counters),
            new RebindingStep(responses, events, counters, traffic, clock),
        }, policies, counters, log);

        policies.Start();
        events.Start();
        traffic.Start();
        status.Start();

        return new PluginRuntime(server, policyDirectory, clock, log, responses, policies, events, counters, traffic, status, answers);
    }

    public bool Serves(IDnsServer server, string policyDirectory)
    {
        return ReferenceEquals(_server, server) && PolicyDirectory == policyDirectory;
    }

    public void Dispose()
    {
        _status.Dispose();
        Policies.Dispose();
        Events.Dispose();
        Traffic.Dispose();
    }
}
