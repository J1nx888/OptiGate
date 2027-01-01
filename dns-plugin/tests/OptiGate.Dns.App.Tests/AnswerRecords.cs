using System.Net;
using System.Text.Json.Nodes;
using OptiGate.Dns.App.Answers;
using OptiGate.Dns.Core;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.App.Tests;

/// <summary>Records, resolved answers, engines with protections and step contexts for the protection tests.</summary>
internal static class AnswerRecords
{
    /// <summary>A non-box client that isn't one of the example policy's devices.</summary>
    public static readonly IPEndPoint Stranger = new(IPAddress.Parse("192.168.1.99"), 40000);

    public static DnsResourceRecord A(string name, string address) =>
        new(name, DnsResourceRecordType.A, DnsClass.IN, 60, new DnsARecordData(IPAddress.Parse(address)));

    public static DnsResourceRecord Aaaa(string name, string address) =>
        new(name, DnsResourceRecordType.AAAA, DnsClass.IN, 60, new DnsAAAARecordData(IPAddress.Parse(address)));

    public static DnsResourceRecord Cname(string name, string target) =>
        new(name, DnsResourceRecordType.CNAME, DnsClass.IN, 60, new DnsCNAMERecordData(target));

    /// <summary>Technitium's NOERROR answer to the request, untagged like a fresh resolution.</summary>
    public static DnsDatagram Answered(DnsDatagram request, params DnsResourceRecord[] answer) =>
        new(request.Identifier, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.NoError, request.Question, answer);

    /// <summary>What DirectQueryAsync returns for one question.</summary>
    public static DnsDatagram Lookup(DnsQuestionRecord question, DnsResponseCode code, params DnsResourceRecord[] answer) =>
        new(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, code, [question], answer);

    /// <summary>TestPolicy's example policy (devices .10, .20, .30) with these protections.</summary>
    public static string ProtectedPolicy(bool aaaaFilter, bool rebinding, params string[] allowed) =>
        Mutated(policy => policy["protections"] = new JsonObject
        {
            ["aaaa_filter"] = aaaaFilter,
            ["rebinding"] = rebinding,
            ["rebinding_allowed"] = new JsonArray(allowed.Select(name => (JsonNode?)name).ToArray()),
        });

    public static PolicyEngine ProtectedEngine(bool aaaaFilter, bool rebinding, params string[] allowed) =>
        new(PolicySnapshot.Parse(ProtectedPolicy(aaaaFilter, rebinding, allowed)));

    /// <summary>What AnswerPipeline hands a step: the normalized client; the context decides the question when asked.</summary>
    public static AnswerContext Context(DnsDatagram request, IPEndPoint client, DnsDatagram response, PolicyEngine engine) =>
        new(request, new ClientAddress(client.Address).Address, response, engine);
}
