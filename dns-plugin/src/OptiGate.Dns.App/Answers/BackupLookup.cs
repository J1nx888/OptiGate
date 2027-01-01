using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// One question for the policy's backup servers after Technitium's own lookup failed: their completed answer
/// (NOERROR or NXDOMAIN), counted as backup_answered, or null, counted as backup_failed. Nothing is asked or
/// counted while the backup is off.
/// </summary>
internal sealed class BackupLookup
{
    readonly IBackupUpstream _upstream;
    readonly PluginCounters _counters;

    public BackupLookup(IBackupUpstream upstream, PluginCounters counters)
    {
        _upstream = upstream;
        _counters = counters;
    }

    public async Task<DnsDatagram?> AnswerAsync(BackupResolver backup, DnsQuestionRecord question)
    {
        if (!backup.IsOn)
            return null;

        DnsDatagram? resolved = await _upstream.ResolveAsync(backup, question);

        if (resolved is null || !IsCompleted(resolved))
        {
            _counters.CountBackupFailed();

            return null;
        }

        _counters.CountBackupAnswered();

        return resolved;
    }

    public static bool IsCompleted(DnsDatagram response)
    {
        return response.RCODE is DnsResponseCode.NoError or DnsResponseCode.NxDomain;
    }
}
