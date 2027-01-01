using System.Net.Sockets;
using DnsServerCore.ApplicationCommon;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;

namespace OptiGate.Dns.App.Answers;

/// <summary>
/// The backup servers over DNS-over-HTTPS, through Technitium's proxy when it has one. One client per server list,
/// replaced only when a policy names other servers. The servers validate DNSSEC themselves, as Quad9 does.
/// </summary>
internal sealed class BackupUpstream : IBackupUpstream
{
    /// <summary>Kept short: the device has already waited for Technitium's own attempt.</summary>
    public const int TimeoutMs = 2000;

    public const int Retries = 1;

    readonly IDnsServer _server;

    Connection? _connection;

    public BackupUpstream(IDnsServer server)
    {
        _server = server;
    }

    public async Task<DnsDatagram?> ResolveAsync(BackupResolver backup, DnsQuestionRecord question)
    {
        DnsClient client = ClientFor(backup);

        try
        {
            return await client.ResolveAsync(question);
        }
        catch (Exception error) when (error is DnsClientException or TimeoutException or OperationCanceledException or IOException or SocketException or HttpRequestException)
        {
            return null;
        }
    }

    /// <summary>The client for the servers: every server asked at once, the first completed answer used.</summary>
    internal DnsClient ClientFor(BackupResolver backup)
    {
        Connection? current = Volatile.Read(ref _connection);

        if (current is not null && current.Servers.SequenceEqual(backup.Servers))
            return current.Client;

        DnsClient client = new(backup.Servers.Select(NameServerAddress.Parse).ToList())
        {
            Timeout = TimeoutMs,
            Retries = Retries,
            Concurrency = backup.Servers.Count,
        };

        if (_server.Proxy is not null)
            client.Proxy = _server.Proxy;

        Volatile.Write(ref _connection, new Connection(backup.Servers, client));

        return client;
    }

    sealed record Connection(IReadOnlyList<string> Servers, DnsClient Client);
}
