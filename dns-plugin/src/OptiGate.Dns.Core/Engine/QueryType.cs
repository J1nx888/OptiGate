namespace OptiGate.Dns.Core;

/// <summary>
/// A query's type as its wire number: the named members are the types the decision order and custom answers tell apart,
/// and any other number is kept as it is ($dnstype compares numbers). Other (0) is never on the wire.
/// </summary>
public enum QueryType : ushort
{
    Other = 0,
    A = 1,
    CNAME = 5,
    PTR = 12,
    MX = 15,
    TXT = 16,
    AAAA = 28,
    SRV = 33,
    HTTPS = 65,
}
