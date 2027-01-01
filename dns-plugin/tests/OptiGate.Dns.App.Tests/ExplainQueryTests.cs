using System.Net;
using System.Text;
using System.Text.Json;
using DnsServerCore.ApplicationCommon;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using OptiGate.Dns.Core.Tests;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

/// <summary>The explain query (docs/backend/dns-plugin.md, "Explain query"): answered for the box only, by the engine in force.</summary>
public sealed class ExplainQueryTests : IDisposable
{
    const string CrunchyrollForKid = "www.crunchyroll.com.a.192-168-1-10.explain.optigate-probe.home.arpa";

    readonly DirectoryInfo _directory = Directory.CreateTempSubdirectory("optigate-dns-");
    readonly FakeDnsServer _server = new();
    readonly App _app = new();

    public void Dispose()
    {
        _app.Dispose();
        _directory.Delete(recursive: true);
    }

    string Config => JsonSerializer.Serialize(new { dir = _directory.FullName });

    async Task StartWithPolicy()
    {
        File.WriteAllText(
            Path.Combine(_directory.FullName, "policy.json"),
            Json([Deny(Suffix("crunchyroll.com"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny")], BlockPageIp));
        await _app.InitializeAsync(_server, Config);
    }

    Task<DnsDatagram?> Ask(string name, IPEndPoint client) =>
        ((IDnsAuthoritativeRequestHandler)_app).ProcessRequestAsync(Queries.For(name, DnsResourceRecordType.TXT), client, DnsTransportProtocol.Udp, true);

    static IReadOnlyList<string> Strings(DnsDatagram? response) =>
        ((DnsTXTRecordData)Assert.Single(Assert.IsType<DnsDatagram>(response).Answer).RDATA).CharacterStrings.Select(text => Encoding.ASCII.GetString(text)).ToList();

    [Fact]
    public async Task The_box_gets_the_engines_explanation_in_one_txt_record_that_is_never_cached()
    {
        await StartWithPolicy();

        DnsDatagram response = Assert.IsType<DnsDatagram>(await Ask(CrunchyrollForKid, Queries.Box));

        DnsResourceRecord record = Assert.Single(response.Answer);
        Assert.Equal(0u, record.TTL);
        Assert.True(response.AuthoritativeAnswer);
        Assert.Equal(DnsServerResponseType.Authoritative, response.Tag);
        Assert.Equal(
            [
                "v=1", "policy=" + TestPolicy.Version, "name=www.crunchyroll.com", "qtype=A", "client=192.168.1.10", "kind=block", "step=6",
                "reason=dns_hard_deny", "block_page=1", "item=decided", "rule=0", "action=deny", "match=suffix:crunchyroll.com",
                "report=dns_hard_deny", "block_page=1",
            ],
            Strings(response));
    }

    [Fact]
    public async Task A_device_gets_no_answer_for_an_explain_name_as_for_any_name_under_the_zone()
    {
        await StartWithPolicy();

        Assert.Null(await Ask(CrunchyrollForKid, Queries.Kid));
        Assert.Null(await Ask("anything.explain.optigate-probe.home.arpa", Queries.Kid));
        Assert.Null(await Ask(App.ProbeName, Queries.Kid));
    }

    [Fact]
    public async Task A_name_under_the_zone_that_isnt_a_question_gets_an_error_string()
    {
        await StartWithPolicy();

        DnsDatagram? response = await Ask("www.crunchyroll.com.ns2.192-168-1-10.explain.optigate-probe.home.arpa", Queries.Box);

        Assert.Equal(["v=1", "error=bad_question"], Strings(response));
    }

    [Fact]
    public async Task Before_a_policy_loads_the_explanation_says_none_and_servfail()
    {
        await _app.InitializeAsync(_server, Config);

        DnsDatagram? response = await Ask(CrunchyrollForKid, Queries.Box);

        Assert.Equal(["v=1", "policy=none", "name=www.crunchyroll.com", "qtype=A", "client=192.168.1.10", "kind=servfail", "step=3"], Strings(response));
    }

    [Fact]
    public async Task The_probe_still_answers_with_the_policy_version()
    {
        await StartWithPolicy();

        Assert.Equal(["policy=" + TestPolicy.Version], Strings(await Ask(App.ProbeName, Queries.Box)));
    }

    [Fact]
    public async Task An_explanation_writes_no_event_and_counts_nothing()
    {
        await StartWithPolicy();

        await Ask(CrunchyrollForKid, Queries.Box);

        Assert.Equal(0, _app.Runtime!.Counters.Queries);
        Assert.Equal(0, _app.Runtime.Counters.Blocked);
        _app.Dispose();

        string events = Path.Combine(_directory.FullName, "events");
        Assert.False(Directory.Exists(events) && Directory.GetFiles(events, "*.jsonl").SelectMany(path => File.ReadAllLines(path)).Any());
    }
}
