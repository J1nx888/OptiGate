using System.Net;
using System.Net.Sockets;

namespace OptiGate.Dns.Core;

/// <summary>
/// An address as the controller writes one into a .rules file: IPv4 as a dotted quad, IPv6 compressed, neither scoped
/// nor IPv4-mapped (common/filterlist_parser.py, Addresses).
/// </summary>
internal static class WrittenAddress
{
    /// <summary>The address, or null for text that isn't one written that way.</summary>
    public static IPAddress? Parse(string value)
    {
        if (value.Contains('%') || !IPAddress.TryParse(value, out IPAddress? address))
            return null;

        bool plain = address.AddressFamily == AddressFamily.InterNetwork || !address.IsIPv4MappedToIPv6;

        return plain && address.ToString() == value ? address : null;
    }

    /// <summary>A network with its host bits cleared, written "address/prefix"; null for anything else.</summary>
    public static IPNetwork? Network(string value)
    {
        if (value.Contains('%') || !IPNetwork.TryParse(value, out IPNetwork network))
            return null;

        return network.ToString() == value ? network : null;
    }
}
