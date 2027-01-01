using System.Collections.Concurrent;
using System.Net;
using System.Net.Mail;
using DnsServerCore.ApplicationCommon;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Proxy;

namespace OptiGate.Dns.App.Tests;

/// <summary>The parts of Technitium's IDnsServer the plugin uses; everything else throws.</summary>
internal sealed class FakeDnsServer : IDnsServer
{
    public const ushort PayloadSize = 1400;

    public ConcurrentQueue<string> Log { get; } = new();

    public string ApplicationName => "OptiGate";

    public string ApplicationFolder => AppContext.BaseDirectory;

    public string ServerDomain => "dns.test";

    public MailAddress ResponsiblePerson { get; } = new("hostadmin@dns.test");

    public IDnsCache DnsCache => throw new NotSupportedException();

    public NetProxy? Proxy => null;

    public IPv6Mode IPv6Mode => IPv6Mode.Disabled;

    public ushort UdpPayloadSize => PayloadSize;

    public void WriteLog(string message) => Log.Enqueue(message);

    public void WriteLog(Exception ex) => Log.Enqueue(ex.ToString());

    public void WriteLog(string message, Exception ex) => Log.Enqueue(message + ": " + ex.Message);

    public bool IsLocallyServedZone(string domain) => false;

    /// <summary>Answers DirectQueryAsync(question), the lookup of a SafeSearch target; null leaves it unsupported.</summary>
    public Func<DnsQuestionRecord, DnsDatagram?>? DirectAnswer { get; set; }

    /// <summary>Every question DirectQueryAsync(question) was asked, in order.</summary>
    public ConcurrentQueue<DnsQuestionRecord> DirectQuestions { get; } = new();

    public Task<DnsDatagram> DirectQueryAsync(DnsQuestionRecord question, int timeout = 4000, CancellationToken cancellationToken = default)
    {
        DirectQuestions.Enqueue(question);

        if (DirectAnswer is null)
            throw new NotSupportedException();

        // The server can return null for a dropped request; the null-forgiving operator lets a test do the same.
        return Task.FromResult(DirectAnswer(question)!);
    }

    public Task<DnsDatagram> DirectQueryAsync(DnsDatagram request, int timeout = 4000, CancellationToken cancellationToken = default) => throw new NotSupportedException();

    public Task<DnsDatagram> DirectQueryAsync(DnsDatagram request, IPEndPoint remoteEP, int timeout = 4000, CancellationToken cancellationToken = default) => throw new NotSupportedException();

    public Task<DnsDatagram> ResolveAsync(DnsQuestionRecord question, CancellationToken cancellationToken = default) => throw new NotSupportedException();
}
