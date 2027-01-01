using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;

namespace OptiGate.Dns.App;

/// <summary>Technitium's log for the plugin, with hook failures limited to one line a minute.</summary>
internal sealed class ServerLog : IPluginLog
{
    static readonly TimeSpan HookFailureInterval = TimeSpan.FromMinutes(1);

    readonly IDnsServer _server;
    readonly TimeProvider _clock;
    long _nextHookFailureTicks;
    long _unreportedFailures;

    public ServerLog(IDnsServer server, TimeProvider clock)
    {
        _server = server;
        _clock = clock;
    }

    public void Write(string message) => _server.WriteLog(message);

    public void Write(string message, Exception error) => _server.WriteLog(message, error);

    /// <summary>A Technitium hook threw. A blocking hook answered SERVFAIL for it; a logging hook lost one event.</summary>
    public void HookFailed(Exception error)
    {
        long now = _clock.GetUtcNow().UtcTicks;
        long next = Interlocked.Read(ref _nextHookFailureTicks);

        if (now < next || Interlocked.CompareExchange(ref _nextHookFailureTicks, now + HookFailureInterval.Ticks, next) != next)
        {
            Interlocked.Increment(ref _unreportedFailures);
            return;
        }

        long unreported = Interlocked.Exchange(ref _unreportedFailures, 0);
        _server.WriteLog($"a query hook failed ({unreported} more failures since the last report)", error);
    }
}
