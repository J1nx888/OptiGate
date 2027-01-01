using System.Net;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Tests;

/// <summary>Requests, responses and client end points for the adapter tests.</summary>
internal static class Queries
{
    public static readonly IPEndPoint Box = new(IPAddress.Loopback, 40000);
    public static readonly IPEndPoint Technitium = new(IPAddress.Any, 0);
    public static readonly IPEndPoint Kid = new(IPAddress.Parse("192.168.1.10"), 40000);
    public static readonly IPEndPoint Bumped = new(IPAddress.Parse("192.168.1.20"), 40000);
    public static readonly IPEndPoint Teen = new(IPAddress.Parse("192.168.1.30"), 40000);

    public static DnsDatagram For(string name, DnsResourceRecordType type, bool edns = false)
    {
        return new DnsDatagram(0x1234, false, DnsOpcode.StandardQuery, false, false, true, false, false, false, DnsResponseCode.NoError,
            [new DnsQuestionRecord(name, type, DnsClass.IN)], null, null, null, edns ? DnsDatagram.EDNS_DEFAULT_UDP_PAYLOAD_SIZE : ushort.MinValue);
    }

    /// <summary>Technitium never sends this to a handler: here it makes Question[0] throw inside the plugin.</summary>
    public static DnsDatagram WithoutQuestion()
    {
        return new DnsDatagram(0x1234, false, DnsOpcode.StandardQuery, false, false, true, false, false, false, DnsResponseCode.NoError, []);
    }

    public static DnsDatagram Resolved(DnsDatagram request, string address)
    {
        DnsQuestionRecord question = request.Question[0];

        return new DnsDatagram(request.Identifier, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.NoError, request.Question,
            [new DnsResourceRecord(question.Name, question.Type, DnsClass.IN, 60, new DnsARecordData(IPAddress.Parse(address)))]);
    }

    /// <summary>Technitium's answer to the plugin's lookup of question: one record of its type, with this TTL.</summary>
    public static DnsDatagram Answer(DnsQuestionRecord question, string address, uint ttl)
    {
        DnsResourceRecordData data = question.Type == DnsResourceRecordType.AAAA
            ? new DnsAAAARecordData(IPAddress.Parse(address))
            : new DnsARecordData(IPAddress.Parse(address));

        return new DnsDatagram(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.NoError, [question],
            [new DnsResourceRecord(question.Name, question.Type, DnsClass.IN, ttl, data)]);
    }

    /// <summary>Technitium's answer when it couldn't resolve question.</summary>
    public static DnsDatagram Failed(DnsQuestionRecord question)
    {
        return new DnsDatagram(0, true, DnsOpcode.StandardQuery, false, false, true, true, false, false, DnsResponseCode.ServerFailure, [question]);
    }
}
