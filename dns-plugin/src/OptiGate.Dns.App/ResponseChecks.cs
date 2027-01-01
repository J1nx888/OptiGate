using DnsServerCore.ApplicationCommon;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App;

/// <summary>The tests on a response that the plugin's hooks share.</summary>
internal static class ResponseChecks
{
    /// <summary>
    /// Technitium's own resolution, fresh (Tag null or Recursive) or from its cache. Blocks, upstream blocks and every
    /// answer a zone or the plugin gave carry another tag; they are never changed or logged as resolved.
    /// </summary>
    public static bool IsResolved(DnsDatagram response)
    {
        return response.Tag is null or DnsServerResponseType.Recursive or DnsServerResponseType.Cached;
    }

    public static bool HasAnswerOfType(DnsDatagram response, DnsResourceRecordType type)
    {
        foreach (DnsResourceRecord record in response.Answer)
        {
            if (record.Type == type)
                return true;
        }

        return false;
    }
}
