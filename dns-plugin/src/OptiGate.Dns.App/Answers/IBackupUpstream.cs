using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>Asks the policy's backup servers one question.</summary>
internal interface IBackupUpstream
{
    /// <summary>The servers' response, or null when none answered.</summary>
    Task<DnsDatagram?> ResolveAsync(BackupResolver backup, DnsQuestionRecord question);
}
