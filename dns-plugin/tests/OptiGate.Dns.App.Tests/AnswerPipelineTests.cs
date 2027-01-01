using System.Net;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class AnswerPipelineTests : IDisposable
{
    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly PluginCounters _counters = new();
    readonly PolicyStore _policies;

    public AnswerPipelineTests()
    {
        File.WriteAllText(Path.Combine(_directory.FullName, PolicyStore.FileName), Json([Bypass(Suffix("free.example"), JsonList("192.168.1.10"))]));
        _policies = new PolicyStore(_directory.FullName, TimeProvider.System, new ServerLog(_server, TimeProvider.System));
        _policies.Poll();
    }

    public void Dispose()
    {
        _policies.Dispose();
        _directory.Delete(recursive: true);
    }

    AnswerPipeline With(params IAnswerStep[] steps) => WithBackup(new RecordingStep(_ => null), steps);

    AnswerPipeline WithBackup(IAnswerStep backup, params IAnswerStep[] steps) => new(backup, steps, _policies, _counters, new ServerLog(_server, TimeProvider.System));

    /// <summary>A step that records each context it gets and answers with `apply`.</summary>
    sealed class RecordingStep : IAnswerStep
    {
        readonly Func<AnswerContext, DnsDatagram?> _apply;

        public RecordingStep(Func<AnswerContext, DnsDatagram?> apply)
        {
            _apply = apply;
        }

        public List<AnswerContext> Seen { get; } = [];

        public Task<DnsDatagram?> ApplyAsync(AnswerContext context)
        {
            Seen.Add(context);

            return Task.FromResult(_apply(context));
        }
    }

    [Fact]
    public async Task Each_step_sees_the_previous_replacement_and_the_last_one_is_answered()
    {
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.A);
        DnsDatagram resolved = Queries.Resolved(request, "192.0.2.10");
        DnsDatagram replacement = Queries.Resolved(request, "192.0.2.20");
        RecordingStep first = new(_ => replacement);
        RecordingStep second = new(_ => null);

        DnsDatagram? response = await With(first, second).RunAsync(request, Queries.Teen, resolved);

        Assert.Same(replacement, response);
        Assert.Same(resolved, Assert.Single(first.Seen).Response);
        Assert.Same(replacement, Assert.Single(second.Seen).Response);
    }

    [Fact]
    public async Task The_backup_step_runs_first_and_is_the_only_step_for_the_box()
    {
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.A);
        DnsDatagram fromBackup = Queries.Resolved(request, "192.0.2.30");
        RecordingStep backup = new(_ => fromBackup);
        RecordingStep step = new(_ => null);
        AnswerPipeline pipeline = WithBackup(backup, step);

        DnsDatagram fromBox = Queries.Resolved(request, "192.0.2.10");
        Assert.Same(fromBackup, await pipeline.RunAsync(request, Queries.Box, fromBox));
        Assert.Same(fromBox, Assert.Single(backup.Seen).Response);
        Assert.Empty(step.Seen);

        Assert.Same(fromBackup, await pipeline.RunAsync(request, Queries.Teen, Queries.Resolved(request, "192.0.2.10")));
        Assert.Same(fromBackup, Assert.Single(step.Seen).Response);
    }

    [Fact]
    public async Task Answers_technitium_did_not_resolve_pass_unchanged_without_a_step()
    {
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.A);
        DnsDatagram replacement = Queries.Resolved(request, "192.0.2.20");
        RecordingStep backup = new(_ => replacement);
        RecordingStep step = new(_ => replacement);
        AnswerPipeline pipeline = WithBackup(backup, step);

        foreach (DnsServerResponseType tag in new[] { DnsServerResponseType.Blocked, DnsServerResponseType.Authoritative, DnsServerResponseType.UpstreamBlocked })
        {
            DnsDatagram tagged = Queries.Resolved(request, "192.0.2.10");
            tagged.Tag = tag;

            Assert.Same(tagged, await pipeline.RunAsync(request, Queries.Teen, tagged));
            Assert.Same(tagged, await pipeline.RunAsync(request, Queries.Box, tagged));
        }

        Assert.Empty(backup.Seen);
        Assert.Empty(step.Seen);
    }

    [Fact]
    public async Task The_context_carries_the_unmapped_client_and_the_decision_for_the_question()
    {
        RecordingStep step = new(_ => null);
        AnswerPipeline pipeline = With(step);

        DnsDatagram free = Queries.For("www.free.example", DnsResourceRecordType.A);
        await pipeline.RunAsync(free, new IPEndPoint(IPAddress.Parse("::ffff:192.168.1.10"), 40000), Queries.Resolved(free, "192.0.2.10"));
        DnsDatagram other = Queries.For("other.example", DnsResourceRecordType.A);
        await pipeline.RunAsync(other, Queries.Kid, Queries.Resolved(other, "192.0.2.10"));

        Assert.Equal(2, step.Seen.Count);
        Assert.Equal(IPAddress.Parse("192.168.1.10"), step.Seen[0].Client);
        Assert.Equal(DecisionKind.AllowBypass, step.Seen[0].Decision.Kind);
        Assert.Same(_policies.Current, step.Seen[0].Engine);
        Assert.Equal(DecisionKind.Allow, step.Seen[1].Decision.Kind);
    }

    [Fact]
    public async Task A_failing_step_answers_servfail_logs_once_a_minute_and_counts_it()
    {
        RecordingStep step = new(_ => throw new InvalidOperationException("step failed"));
        AnswerPipeline pipeline = With(step);
        DnsDatagram request = Queries.For("www.example.com", DnsResourceRecordType.A);

        DnsDatagram? first = await pipeline.RunAsync(request, Queries.Teen, Queries.Resolved(request, "192.0.2.10"));
        DnsDatagram? second = await pipeline.RunAsync(request, Queries.Teen, Queries.Resolved(request, "192.0.2.10"));

        foreach (DnsDatagram? response in new[] { first, second })
        {
            Assert.NotNull(response);
            Assert.Equal(DnsResponseCode.ServerFailure, response.RCODE);
            Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        }

        Assert.Single(_server.Log, line => line.Contains("query hook failed"));
        Assert.Equal(2, _counters.ServFail);
    }
}
