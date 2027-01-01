using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// An address from a DNS answer, IPv4-mapped IPv6 unmapped, and whether it points into a home network: the ranges
/// rebinding protection keeps public names out of.
/// </summary>
public readonly record struct AnswerAddress
{
    // This network, private, shared (CGNAT), loopback, link-local, multicast and broadcast IPv4; unspecified, loopback, unique-local and
    // link-local IPv6.
    static readonly IPNetwork[] PrivateRanges =
    [
        IPNetwork.Parse("0.0.0.0/8"),
        IPNetwork.Parse("10.0.0.0/8"),
        IPNetwork.Parse("100.64.0.0/10"),
        IPNetwork.Parse("127.0.0.0/8"),
        IPNetwork.Parse("169.254.0.0/16"),
        IPNetwork.Parse("172.16.0.0/12"),
        IPNetwork.Parse("192.168.0.0/16"),
        IPNetwork.Parse("224.0.0.0/4"),
        IPNetwork.Parse("255.255.255.255/32"),
        IPNetwork.Parse("::/128"),
        IPNetwork.Parse("::1/128"),
        IPNetwork.Parse("fc00::/7"),
        IPNetwork.Parse("fe80::/10"),
    ];

    // IPv6 forms that carry an IPv4 address a network may route to: NAT64's well-known prefix (the last 32 bits) and
    // 6to4 (bits 16-47).
    static readonly IPNetwork Nat64 = IPNetwork.Parse("64:ff9b::/96");
    static readonly IPNetwork SixToFour = IPNetwork.Parse("2002::/16");

    public AnswerAddress(IPAddress address)
    {
        Address = address.IsIPv4MappedToIPv6 ? address.MapToIPv4() : address;
    }

    public IPAddress Address { get; }

    public bool IsPrivate => InPrivateRange(Address) || (EmbeddedIPv4(Address) is IPAddress inner && InPrivateRange(inner));

    static bool InPrivateRange(IPAddress address)
    {
        foreach (IPNetwork range in PrivateRanges)
        {
            if (range.Contains(address))
                return true;
        }

        return false;
    }

    static IPAddress? EmbeddedIPv4(IPAddress address)
    {
        if (Nat64.Contains(address))
            return new IPAddress(address.GetAddressBytes()[12..16]);

        if (SixToFour.Contains(address))
            return new IPAddress(address.GetAddressBytes()[2..6]);

        return null;
    }
}
