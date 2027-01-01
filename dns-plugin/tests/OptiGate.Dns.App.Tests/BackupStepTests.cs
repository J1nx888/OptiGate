using System.Text.Json.Nodes;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.App.Tests.AnswerRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class BackupStepTests : IDisposable
{
    const string Google = "https://dns.google/dns-query (8.8.8.8)";
    const string GoogleSecond = "https://dns.google/dns-query (8.8.4.4)";

    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly PluginCounters _counters = new();
    readonly FakeBackupUpstream _upstream = new();
    readonly EventSpool _events;
    readonly TrafficCounts _traffic;
    readonly BackupStep _step;

    public BackupStepTests()
    {
        BackupLookup backup = new(_upstream, _counters);
        ServerLog log = new(_server, TimeProvider.System);

        _events = new EventSpool(Path.Combine(_directory.FullName, EventSpool.DirectoryName), TimeProvider.System, log);
        _traffic = new TrafficCounts(Path.Combine(_directory.FullName, TrafficCounts.DirectoryName), TimeProvider.System, log);
        _step = new BackupStep(backup, new ResponseFactory(_server, backup), _events, _counters, _traffic, TimeProvider.System);
    }

    public void Dispose()
    {
        _events.Dispose();
        _traffic.Dispose();
        _directory.Delete(recursive: true);
    }

    static DnsDatagram Request => Queries.For("www.example.com", DnsResourceRecordType.A);

    /// <summary>The example policy's devices with these rules and the two Google servers as the backup.</summary>
    static PolicyEngine EngineWithBackup(params string[] rules)
    {
        JsonObject policy = JsonNode.Parse(Json(rules))!.AsObject();
        policy["backup_resolver"] = new JsonArray(Google, GoogleSecond);

        return new PolicyEngine(PolicySnapshot.Parse(policy.ToJsonString()));
    }

    static DnsDatagram Failed(DnsDatagram request, DnsServerResponseType? tag = null) =>
        new(request.Identifier, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.ServerFailure, request.Question)
        {
            Tag = tag,
        };

    void AnswerThroughAlias(string target) =>
        _upstream.Answer = question => Lookup(question, DnsResponseCode.NoError, Cname(question.Name, target), A(target, "192.0.2.10"));

    [Fact]
    public async Task A_failed_resolution_is_answered_by_the_backup_servers()
    {
        _upstream.Answer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup()));

        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
        Assert.Equal(Request.Identifier, response.Identifier);
        Assert.Equal("192.0.2.10", Assert.IsType<DnsARecordData>(Assert.Single(response.Answer).RDATA).Address.ToString());
        Assert.Equal(DnsServerResponseType.Recursive, response.Tag);
        Assert.True(ResponseChecks.IsResolved(response));
        Assert.Equal((1, 0), (_counters.BackupAnswered, _counters.BackupFailed));

        (IReadOnlyList<string> servers, DnsQuestionRecord asked) = Assert.Single(_upstream.Asked);
        Assert.Equal(new[] { Google, GoogleSecond }, servers);
        Assert.Equal(("www.example.com", DnsResourceRecordType.A, DnsClass.IN), (asked.Name, asked.Type, asked.Class));
    }

    [Fact]
    public async Task A_name_the_backup_servers_say_does_not_exist_is_answered_nxdomain()
    {
        _upstream.Answer = question => Lookup(question, DnsResponseCode.NxDomain);

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup()));

        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NxDomain, response.RCODE);
        Assert.Equal(1, _counters.BackupAnswered);
    }

    [Theory]
    [InlineData(DnsServerResponseType.Recursive)]
    [InlineData(DnsServerResponseType.Cached)]
    public async Task A_failure_technitium_resolved_or_cached_is_retried(DnsServerResponseType tag)
    {
        _upstream.Answer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request, tag), EngineWithBackup()));

        Assert.NotNull(response);
        Assert.Single(_upstream.Asked);
    }

    [Fact]
    public async Task The_boxs_own_failed_lookup_is_answered_by_the_backup_servers()
    {
        _upstream.Answer = question => Lookup(question, DnsResponseCode.NoError, A(question.Name, "192.0.2.10"));

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Box, Failed(Request), EngineWithBackup()));

        Assert.NotNull(response);
        Assert.Equal(DnsResponseCode.NoError, response.RCODE);
    }

    [Fact]
    public async Task A_backup_answer_through_an_alias_to_a_blocked_name_is_blocked()
    {
        AnswerThroughAlias("ads.blocked.example");

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup(Deny(Suffix("blocked.example")))));

        Assert.NotNull(response);
        Assert.Equal(DnsServerResponseType.Blocked, response.Tag);
        Assert.Equal("0.0.0.0", Assert.IsType<DnsARecordData>(Assert.Single(response.Answer).RDATA).Address.ToString());
        Assert.Equal(1, _counters.Blocked);
    }

    [Fact]
    public async Task A_backup_answer_through_an_alias_to_an_allowed_name_is_kept()
    {
        AnswerThroughAlias("cdn.example.net");

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup(Deny(Suffix("blocked.example")))));

        Assert.NotNull(response);
        Assert.Equal(2, response.Answer.Count);
        Assert.Equal(DnsServerResponseType.Recursive, response.Tag);
    }

    [Fact]
    public async Task On_the_bypass_path_the_alias_is_not_checked_as_technitium_skips_its_re_check()
    {
        AnswerThroughAlias("ads.blocked.example");
        PolicyEngine engine = EngineWithBackup(Bypass(Suffix("example.com"), JsonList("192.168.1.10")), Deny(Suffix("blocked.example")));

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), engine));

        Assert.NotNull(response);
        Assert.Equal(DnsServerResponseType.Recursive, response.Tag);
    }

    [Fact]
    public async Task A_resolved_answer_never_reaches_the_backup_servers()
    {
        DnsDatagram resolved = Answered(Request, A("www.example.com", "192.0.2.10"));

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, resolved, EngineWithBackup()));

        Assert.Null(response);
        Assert.Empty(_upstream.Asked);
    }

    [Fact]
    public async Task A_name_that_does_not_exist_never_reaches_the_backup_servers()
    {
        DnsDatagram resolved = Lookup(Request.Question[0], DnsResponseCode.NxDomain);

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, resolved, EngineWithBackup()));

        Assert.Null(response);
        Assert.Empty(_upstream.Asked);
    }

    [Fact]
    public async Task Without_backup_servers_a_failure_stays_a_failure()
    {
        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), new PolicyEngine(PolicySnapshot.Parse(Example))));

        Assert.Null(response);
        Assert.Empty(_upstream.Asked);
        Assert.Equal((0, 0), (_counters.BackupAnswered, _counters.BackupFailed));
    }

    [Fact]
    public async Task A_servfail_the_plugin_gave_itself_is_not_retried()
    {
        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, ResponseFactory.ServFail(Request), EngineWithBackup()));

        Assert.Null(response);
        Assert.Empty(_upstream.Asked);
    }

    [Fact]
    public async Task No_answer_from_the_backup_servers_keeps_the_failure()
    {
        _upstream.Answer = _ => null;

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup()));

        Assert.Null(response);
        Assert.Equal((0, 1), (_counters.BackupAnswered, _counters.BackupFailed));
    }

    [Theory]
    [InlineData(DnsResponseCode.ServerFailure)]
    [InlineData(DnsResponseCode.Refused)]
    public async Task A_failure_from_the_backup_servers_keeps_the_failure(DnsResponseCode code)
    {
        _upstream.Answer = question => Lookup(question, code);

        DnsDatagram? response = await _step.ApplyAsync(Context(Request, Queries.Kid, Failed(Request), EngineWithBackup()));

        Assert.Null(response);
        Assert.Equal((0, 1), (_counters.BackupAnswered, _counters.BackupFailed));
    }
}
