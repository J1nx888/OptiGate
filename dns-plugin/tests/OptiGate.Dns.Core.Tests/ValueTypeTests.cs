using System.Net;
using System.Net.Sockets;

namespace OptiGate.Dns.Core.Tests;

public sealed class ValueTypeTests
{
    [Theory]
    [InlineData("127.0.0.1")]
    [InlineData("127.10.20.30")]
    [InlineData("::1")]
    [InlineData("0.0.0.0")]
    [InlineData("::")]
    [InlineData("::ffff:127.0.0.1")]
    public void Loopback_and_unspecified_addresses_are_the_box(string address)
    {
        Assert.True(new ClientAddress(IPAddress.Parse(address)).IsBox);
    }

    [Theory]
    [InlineData("192.168.1.10")]
    [InlineData("::ffff:192.168.1.10")]
    [InlineData("10.0.0.1")]
    [InlineData("fe80::1")]
    public void Lan_addresses_are_not_the_box(string address)
    {
        Assert.False(new ClientAddress(IPAddress.Parse(address)).IsBox);
    }

    [Fact]
    public void An_ipv4_mapped_address_is_unmapped()
    {
        ClientAddress client = new(IPAddress.Parse("::ffff:192.168.1.10"));

        Assert.Equal(IPAddress.Parse("192.168.1.10"), client.Address);
        Assert.Equal(AddressFamily.InterNetwork, client.Address.AddressFamily);
    }

    [Fact]
    public void A_query_name_is_lower_cased_without_its_root_dot()
    {
        Assert.Equal("www.example.com", new QueryName("WWW.Example.COM.").Value);
        Assert.Equal("example.com", new QueryName("example.com").Value);
        Assert.Equal("", new QueryName(".").Value);
    }

    [Theory]
    [InlineData((ushort)1, QueryType.A)]
    [InlineData((ushort)16, QueryType.TXT)]
    [InlineData((ushort)28, QueryType.AAAA)]
    [InlineData((ushort)65, QueryType.HTTPS)]
    [InlineData((ushort)15, QueryType.MX)]
    [InlineData((ushort)64, (QueryType)64)]
    public void Wire_values_map_to_the_types_the_policy_names(ushort value, QueryType expected)
    {
        Assert.Equal(expected, QueryTypes.FromValue(value));
    }

    [Fact]
    public void A_safesearch_decision_carries_only_its_target()
    {
        Decision decision = Decision.SafeSearch("forcesafesearch.google.com");

        Assert.Equal(DecisionKind.SafeSearch, decision.Kind);
        Assert.Equal("forcesafesearch.google.com", decision.Target);
        Assert.False(decision.BlockPage);
        Assert.Null(decision.Reason);
        Assert.Null(decision.Address);
        Assert.Throws<ArgumentException>(() => Decision.SafeSearch(""));
    }
}
