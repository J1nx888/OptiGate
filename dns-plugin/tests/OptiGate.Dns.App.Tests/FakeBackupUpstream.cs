using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Tests;

/// <summary>Backup servers that answer every question with Answer, and record what they were asked.</summary>
internal sealed class FakeBackupUpstream : IBackupUpstream
{
    public Func<DnsQuestionRecord, DnsDatagram?> Answer { get; set; } = _ => null;

    public List<(IReadOnlyList<string> Servers, DnsQuestionRecord Question)> Asked { get; } = [];

    /// <summary>A response factory whose backup servers are a fresh fake, never asked while the policy has no backup.</summary>
    public static ResponseFactory Responses(FakeDnsServer server) => new(server, new BackupLookup(new FakeBackupUpstream(), new PluginCounters()));

    public Task<DnsDatagram?> ResolveAsync(BackupResolver backup, DnsQuestionRecord question)
    {
        Asked.Add((backup.Servers, question));

        return Task.FromResult(Answer(question));
    }
}
