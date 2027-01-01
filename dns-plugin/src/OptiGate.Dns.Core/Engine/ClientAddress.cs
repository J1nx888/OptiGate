using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>A query's client address as the policy sees it: IPv4-mapped IPv6 unmapped, and the box recognised.</summary>
public readonly record struct ClientAddress
{
    public ClientAddress(IPAddress address)
    {
        Address = address.IsIPv4MappedToIPv6 ? address.MapToIPv4() : address;
    }

    public IPAddress Address { get; }

    /// <summary>Technitium's own lookups (0.0.0.0 and ::) and anything on loopback, Squid included. Never filtered.</summary>
    public bool IsBox => IPAddress.IsLoopback(Address) || Address.Equals(IPAddress.Any) || Address.Equals(IPAddress.IPv6Any);
}
