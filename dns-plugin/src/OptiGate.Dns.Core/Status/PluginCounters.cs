using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>The plugin's counters since it started; WriteTo uses status.json's exact names.</summary>
public sealed class PluginCounters
{
    long _queries;
    long _blocked;
    long _noData;
    long _nxDomain;
    long _servFail;
    long _refused;
    long _local;
    long _rewritten;
    long _bypassed;
    long _aaaaFiltered;
    long _rebindingBlocked;
    long _backupAnswered;
    long _backupFailed;

    public long Queries => Interlocked.Read(ref _queries);

    public long Blocked => Interlocked.Read(ref _blocked);

    public long NoData => Interlocked.Read(ref _noData);

    public long NxDomain => Interlocked.Read(ref _nxDomain);

    public long ServFail => Interlocked.Read(ref _servFail);

    /// <summary>A filter list's REFUSED answers.</summary>
    public long Refused => Interlocked.Read(ref _refused);

    public long Local => Interlocked.Read(ref _local);

    public long Rewritten => Interlocked.Read(ref _rewritten);

    public long Bypassed => Interlocked.Read(ref _bypassed);

    public long AaaaFiltered => Interlocked.Read(ref _aaaaFiltered);

    public long RebindingBlocked => Interlocked.Read(ref _rebindingBlocked);

    /// <summary>Failed resolutions the backup servers answered.</summary>
    public long BackupAnswered => Interlocked.Read(ref _backupAnswered);

    /// <summary>Failed resolutions the backup servers couldn't answer either.</summary>
    public long BackupFailed => Interlocked.Read(ref _backupFailed);

    /// <summary>One question from a device, as IsAllowedAsync sees it.</summary>
    public void CountQuery(bool bypassed)
    {
        Interlocked.Increment(ref _queries);

        if (bypassed)
            Interlocked.Increment(ref _bypassed);
    }

    /// <summary>An answer the plugin gave itself.</summary>
    public void CountAnswer(DecisionKind kind)
    {
        switch (kind)
        {
            case DecisionKind.Block:
                Interlocked.Increment(ref _blocked);
                break;

            case DecisionKind.NoData:
                Interlocked.Increment(ref _noData);
                break;

            case DecisionKind.NxDomain:
                Interlocked.Increment(ref _nxDomain);
                break;

            case DecisionKind.ServFail:
                Interlocked.Increment(ref _servFail);
                break;

            case DecisionKind.Local:
                Interlocked.Increment(ref _local);
                break;

            case DecisionKind.Refused:
                Interlocked.Increment(ref _refused);
                break;

            case DecisionKind.SafeSearch:
            case DecisionKind.Rewrite:
                Interlocked.Increment(ref _rewritten);
                break;
        }
    }

    public void CountAaaaFiltered() => Interlocked.Increment(ref _aaaaFiltered);

    public void CountRebindingBlocked() => Interlocked.Increment(ref _rebindingBlocked);

    public void CountBackupAnswered() => Interlocked.Increment(ref _backupAnswered);

    public void CountBackupFailed() => Interlocked.Increment(ref _backupFailed);

    /// <summary>Writes the "counters" property of status.json.</summary>
    public void WriteTo(Utf8JsonWriter json)
    {
        json.WriteStartObject("counters");
        json.WriteNumber("queries", Queries);
        json.WriteNumber("blocked", Blocked);
        json.WriteNumber("nodata", NoData);
        json.WriteNumber("nxdomain", NxDomain);
        json.WriteNumber("servfail", ServFail);
        json.WriteNumber("refused", Refused);
        json.WriteNumber("local", Local);
        json.WriteNumber("rewritten", Rewritten);
        json.WriteNumber("bypassed", Bypassed);
        json.WriteNumber("aaaa_filtered", AaaaFiltered);
        json.WriteNumber("rebinding_blocked", RebindingBlocked);
        json.WriteNumber("backup_answered", BackupAnswered);
        json.WriteNumber("backup_failed", BackupFailed);
        json.WriteEndObject();
    }
}
