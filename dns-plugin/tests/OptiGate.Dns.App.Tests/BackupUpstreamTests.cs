using System.Diagnostics;
using System.Text.Json.Nodes;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

public sealed class BackupUpstreamTests
{
    /// <summary>A documentation address (TEST-NET-1): nothing answers there.</summary>
    const string Unreachable = "https://dns.test/dns-query (192.0.2.1)";

    /// <summary>The client's timeout and retry, plus slack for a slow test machine.</summary>
    static readonly TimeSpan Bound = TimeSpan.FromMilliseconds(BackupUpstream.TimeoutMs * (BackupUpstream.Retries + 1)) + TimeSpan.FromSeconds(5);

    [Fact]
    public void Every_server_of_every_provider_is_asked_at_once_by_one_client_kept_across_policies()
    {
        string[] servers =
        [
            "https://cloudflare-dns.com/dns-query (1.1.1.1)",
            "https://cloudflare-dns.com/dns-query (1.0.0.1)",
            "https://dns.google/dns-query (8.8.8.8)",
            "https://dns.google/dns-query (8.8.4.4)",
        ];
        BackupResolver Backup() => PolicySnapshot.Parse(Mutated(policy => policy["backup_resolver"] = new JsonArray(servers.Select(server => (JsonNode?)server).ToArray()))).Backup;
        BackupUpstream upstream = new(new FakeDnsServer());

        DnsClient client = upstream.ClientFor(Backup());

        Assert.Equal(servers.Length, client.Concurrency);
        Assert.Same(client, upstream.ClientFor(Backup()));
    }

    [Fact]
    public async Task Servers_that_never_answer_give_no_answer_within_the_timeout_instead_of_an_exception()
    {
        BackupResolver backup = PolicySnapshot.Parse(Mutated(policy => policy["backup_resolver"] = new JsonArray(Unreachable))).Backup;
        BackupUpstream upstream = new(new FakeDnsServer());
        Stopwatch clock = Stopwatch.StartNew();

        DnsDatagram? response = await upstream.ResolveAsync(backup, new DnsQuestionRecord("www.example.com", DnsResourceRecordType.A, DnsClass.IN));

        Assert.True(response is null || response.RCODE != DnsResponseCode.NoError);
        Assert.True(clock.Elapsed < Bound, $"took {clock.Elapsed}");
    }
}
