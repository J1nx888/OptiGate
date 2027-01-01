using System.Net;
using System.Reflection;
using System.Runtime.CompilerServices;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App;

/// <summary>
/// The OptiGate DNS App, Technitium's entry point (docs/backend/dns-plugin.md). Every recursive query from a device
/// is decided by the policy engine before Technitium looks at its cache. Anything that goes wrong answers SERVFAIL,
/// because Technitium itself would resolve the query unfiltered (it fails open on an app's exception). Technitium's
/// resolved answers then pass the answer steps (AnswerPipeline), which can still turn one into a block.
///
/// Each Technitium hook is a guard around a NoInlining method that does its work. A method's own try/catch can't
/// catch what .NET throws while compiling that method, such as an OptiGate.Dns.Core that doesn't load, which
/// Technitium would answer unfiltered (a release whose OptiGate.Dns.Core.dll is missing). The
/// guards name only Technitium's types, which the plugin is always built against (technitium-builder builds it for
/// each release), and ResponseFactory.ServFail; a task that faults later fails closed the same way.
/// </summary>
public sealed class App :
    IDnsApplication,
    IDnsRequestBlockingHandler,
    IDnsAuthoritativeRequestHandler,
    IDnsPostProcessor,
    IDnsQueryLogger,
    IDnsApplicationPreference
{
    public const string ProbeName = "optigate-probe.home.arpa";

    static readonly string PluginVersion =
        typeof(App).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion ?? "unknown";

    static readonly Task<bool> Allowed = Task.FromResult(true);
    static readonly Task<bool> NotAllowed = Task.FromResult(false);
    static readonly Task<DnsDatagram?> NoAnswer = Task.FromResult<DnsDatagram?>(null);

    readonly Lock _initializing = new();
    PluginRuntime? _runtime;
    IDnsServer? _server;
    const long GuardLogIntervalMs = 60_000;

    long _nextGuardLogMs;

    public string? Description => "Decides every device query with OptiGate's policy (/config/dns/policy.json) and answers OptiGate's health probe.";

    public byte Preference => 10;

    internal PluginRuntime? Runtime => Volatile.Read(ref _runtime);

    // A failure here reaches Technitium, which logs it; the runtime stays null and every hook fails closed.
    public Task InitializeAsync(IDnsServer dnsServer, string? config)
    {
        Volatile.Write(ref _server, dnsServer);

        return Initialize(dnsServer, config);
    }

    public Task<bool> IsAllowedAsync(DnsDatagram request, IPEndPoint remoteEP)
    {
        try
        {
            return IsAllowed(request, remoteEP);
        }
        catch (Exception error)
        {
            GuardFailed(error);

            return NotAllowed;
        }
    }

    public Task<DnsDatagram?> ProcessRequestAsync(DnsDatagram request, IPEndPoint remoteEP)
    {
        try
        {
            return ClosedOnFault(ProcessRequest(request, remoteEP), request);
        }
        catch (Exception error)
        {
            GuardFailed(error);

            return Task.FromResult<DnsDatagram?>(ResponseFactory.ServFail(request));
        }
    }

    Task<DnsDatagram?> IDnsAuthoritativeRequestHandler.ProcessRequestAsync(
        DnsDatagram request,
        IPEndPoint remoteEP,
        DnsTransportProtocol protocol,
        bool isRecursionAllowed)
    {
        try
        {
            return AnswerBoxQuery(request, remoteEP);
        }
        catch (Exception error)
        {
            // As AnswerBoxQuery's own failures: the probe or explain query goes unanswered, and the watchdog acts.
            GuardFailed(error);

            return NoAnswer;
        }
    }

    public Task<DnsDatagram?> PostProcessAsync(DnsDatagram request, IPEndPoint remoteEP, DnsTransportProtocol protocol, DnsDatagram response)
    {
        try
        {
            return ClosedOnFault(PostProcess(request, remoteEP, response), request);
        }
        catch (Exception error)
        {
            // The box can't be told from a device here: its answers fail closed too.
            GuardFailed(error);

            return Task.FromResult<DnsDatagram?>(ResponseFactory.ServFail(request));
        }
    }

    public Task InsertLogAsync(DateTime timestamp, DnsDatagram request, IPEndPoint remoteEP, DnsTransportProtocol protocol, DnsDatagram response)
    {
        try
        {
            return InsertLog(timestamp, request, remoteEP, response);
        }
        catch (Exception error)
        {
            GuardFailed(error);

            return Task.CompletedTask;
        }
    }

    public void Dispose()
    {
        try
        {
            DisposeRuntime();
        }
        catch (Exception error)
        {
            GuardFailed(error);
        }
    }

    // An answer task that faults (after an await, outside the work's own try) is SERVFAIL too, never Technitium's
    // unfiltered fallback. A task that already succeeded passes as it is.
    internal Task<DnsDatagram?> ClosedOnFault(Task<DnsDatagram?> answer, DnsDatagram request) =>
        answer.IsCompletedSuccessfully ? answer : ClosedOnFaultAsync(answer, request);

    async Task<DnsDatagram?> ClosedOnFaultAsync(Task<DnsDatagram?> answer, DnsDatagram request)
    {
        try
        {
            return await answer;
        }
        catch (Exception error)
        {
            GuardFailed(error);

            return ResponseFactory.ServFail(request);
        }
    }

    // What fails below a guard usually fails on every query until Technitium reloads the app: a line a minute at most.
    void GuardFailed(Exception error)
    {
        long now = Environment.TickCount64;
        long next = Interlocked.Read(ref _nextGuardLogMs);

        if (now < next || Interlocked.CompareExchange(ref _nextGuardLogMs, now + GuardLogIntervalMs, next) != next)
            return;

        Volatile.Read(ref _server)?.WriteLog("the OptiGate DNS App can't run its code (answering SERVFAIL)", error);
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task Initialize(IDnsServer dnsServer, string? config)
    {
        PluginConfig settings = PluginConfig.Parse(config);

        lock (_initializing)
        {
            PluginRuntime? current = Runtime;

            if (current is not null && current.Serves(dnsServer, settings.PolicyDirectory))
                return Task.CompletedTask;

            Volatile.Write(ref _runtime, PluginRuntime.Start(dnsServer, settings.PolicyDirectory, PluginVersion));
            current?.Dispose();
        }

        return Task.CompletedTask;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task<bool> IsAllowed(DnsDatagram request, IPEndPoint remoteEP)
    {
        ClientAddress client = new(remoteEP.Address);

        if (client.IsBox)
            return Allowed;

        PluginRuntime? runtime = Runtime;

        if (runtime is null)
            return NotAllowed;

        try
        {
            DnsQuestionRecord question = request.Question[0];
            Decision decision = runtime.Policies.Current.Decide(client.Address, question.Name, QueryTypes.FromValue((ushort)question.Type));
            bool bypass = decision.Kind == DecisionKind.AllowBypass;

            runtime.Counters.CountQuery(bypass);

            return bypass ? Allowed : NotAllowed;
        }
        catch (Exception error)
        {
            runtime.Log.HookFailed(error);

            return NotAllowed;
        }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task<DnsDatagram?> ProcessRequest(DnsDatagram request, IPEndPoint remoteEP)
    {
        ClientAddress client = new(remoteEP.Address);

        if (client.IsBox)
            return NoAnswer;

        PluginRuntime? runtime = Runtime;

        if (runtime is null)
            return Task.FromResult<DnsDatagram?>(ResponseFactory.ServFail(request));

        return AnswerDeviceAsync(runtime, request, client);
    }

    // A device's decision and answer. A SafeSearch answer waits for its target's lookup, and a failed lookup counts as
    // the SERVFAIL it answers.
    static async Task<DnsDatagram?> AnswerDeviceAsync(PluginRuntime runtime, DnsDatagram request, ClientAddress client)
    {
        try
        {
            DnsQuestionRecord question = request.Question[0];
            QueryName name = new(question.Name);
            PolicyEngine engine = runtime.Policies.Current;
            Decision decision = engine.Decide(client.Address, name.Value, QueryTypes.FromValue((ushort)question.Type));
            DnsDatagram? response = await runtime.Responses.ForAsync(request, decision, engine);

            if (response is not null)
            {
                runtime.Counters.CountAnswer(response.RCODE == DnsResponseCode.ServerFailure ? DecisionKind.ServFail : decision.Kind);

                // The Report's figures count a block without a Report reason too (a player's deny, anti-DoH): it isn't an
                // allowed lookup. A filter list's REFUSED and SERVFAIL answers are its blocks too; a SERVFAIL without a
                // reason (no policy, a failed lookup) isn't, and neither is the HTTPS-record strip.
                if (decision.CountsAsBlock)
                    runtime.Traffic.CountBlock(
                        runtime.Clock.GetUtcNow(),
                        client.Address.ToString(),
                        decision.Reason,
                        decision.CategoryId,
                        decision.ListId);
            }

            if (decision.Kind == DecisionKind.Rewrite)
                runtime.Events.Record(DnsEvent.Rewrite(
                    runtime.Clock.GetUtcNow(),
                    client.Address.ToString(),
                    name.Value,
                    question.Type.ToString(),
                    decision.Reason!,
                    decision.ListId!.Value));
            else if (decision.Reason is string reason)
                runtime.Events.Record(DnsEvent.Block(
                    runtime.Clock.GetUtcNow(),
                    client.Address.ToString(),
                    name.Value,
                    question.Type.ToString(),
                    reason,
                    decision.CategoryId,
                    decision.ListId));

            return response;
        }
        catch (Exception error)
        {
            runtime.Log.HookFailed(error);
            runtime.Counters.CountAnswer(DecisionKind.ServFail);

            return ResponseFactory.ServFail(request);
        }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task<DnsDatagram?> AnswerBoxQuery(DnsDatagram request, IPEndPoint remoteEP)
    {
        PluginRuntime? runtime = Runtime;

        try
        {
            DnsQuestionRecord question = request.Question[0];

            // Runs for every query, so the cheap tests go first: only the box's TXT queries are answered here, so a device
            // gets for the probe and every explain name what it gets for any other name under the zone.
            if (question.Type != DnsResourceRecordType.TXT || !new ClientAddress(remoteEP.Address).IsBox)
                return NoAnswer;

            string name = new QueryName(question.Name).Value;

            if (name != ProbeName && !ExplainQuestion.IsUnder(name))
                return NoAnswer;

            if (runtime is null)
                return NoAnswer;

            PolicyEngine engine = runtime.Policies.Current;

            if (name == ProbeName)
                return Task.FromResult<DnsDatagram?>(runtime.Responses.Probe(request, engine.Version));

            return Task.FromResult<DnsDatagram?>(runtime.Responses.Explain(request, ExplainAnswerFor(runtime, engine, name)));
        }
        catch (Exception error)
        {
            // No answer lets Technitium continue as for any other name; the probe then fails and the watchdog acts.
            runtime?.Log.HookFailed(error);

            return NoAnswer;
        }
    }

    // The box's explain query (docs/backend/dns-plugin.md, "Explain query"), answered by the engine in force. It writes no
    // event and counts nothing: the counters and the Report describe device traffic.
    static ExplainAnswer ExplainAnswerFor(PluginRuntime runtime, PolicyEngine engine, string name)
    {
        if (ExplainQuestion.Parse(name) is not ExplainQuestion question)
            return ExplainAnswer.Failure(ExplainAnswer.BadQuestion);

        try
        {
            return ExplainAnswer.For(question, engine.Version, engine.Explain(question.Client, question.Name, question.Type));
        }
        catch (Exception error)
        {
            runtime.Log.HookFailed(error);

            return ExplainAnswer.Failure(ExplainAnswer.Failed);
        }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task<DnsDatagram?> PostProcess(DnsDatagram request, IPEndPoint remoteEP, DnsDatagram response)
    {
        PluginRuntime? runtime = Runtime;

        // Without a runtime a device's answer can't be checked: SERVFAIL, as its question got; the box keeps its own.
        if (runtime is null)
            return Task.FromResult<DnsDatagram?>(new ClientAddress(remoteEP.Address).IsBox ? response : ResponseFactory.ServFail(request));

        return runtime.Answers.RunAsync(request, remoteEP, response);
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    Task InsertLog(DateTime timestamp, DnsDatagram request, IPEndPoint remoteEP, DnsDatagram response)
    {
        PluginRuntime? runtime = Runtime;

        if (runtime is null)
            return Task.CompletedTask;

        try
        {
            ClientAddress client = new(remoteEP.Address);

            // Once per response sent: the Report's lookup count (IsAllowedAsync also runs for CNAME re-checks).
            if (!client.IsBox)
                runtime.Traffic.CountLookup(new DateTimeOffset(DateTime.SpecifyKind(timestamp, DateTimeKind.Utc)), client.Address.ToString());

            if (ResolvedLookup(timestamp, request, remoteEP, response) is DnsEvent resolved)
                runtime.Events.Record(resolved);
        }
        catch (Exception error)
        {
            runtime.Log.HookFailed(error);
        }

        return Task.CompletedTask;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    void DisposeRuntime()
    {
        lock (_initializing)
        {
            Interlocked.Exchange(ref _runtime, null)?.Dispose();
        }
    }

    // A device's A or AAAA lookup that Technitium resolved, recursively or from its cache, to addresses.
    static DnsEvent? ResolvedLookup(DateTime timestamp, DnsDatagram request, IPEndPoint remoteEP, DnsDatagram response)
    {
        if (request.Question.Count != 1)
            return null;

        DnsQuestionRecord question = request.Question[0];

        if (question.Type is not (DnsResourceRecordType.A or DnsResourceRecordType.AAAA))
            return null;

        if (!ResponseChecks.IsResolved(response))
            return null;

        ClientAddress client = new(remoteEP.Address);

        if (client.IsBox || !ResponseChecks.HasAnswerOfType(response, question.Type))
            return null;

        DateTimeOffset at = new(DateTime.SpecifyKind(timestamp, DateTimeKind.Utc));

        return DnsEvent.Resolved(at, client.Address.ToString(), new QueryName(question.Name).Value, question.Type.ToString());
    }
}
