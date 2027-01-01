using System.Net;

namespace OptiGate.Dns.Core.Tests;

public sealed class AnswerAddressTests
{
    [Theory]
    [InlineData("0.0.0.0")]
    [InlineData("0.255.255.255")]
    [InlineData("10.0.0.1")]
    [InlineData("100.64.0.1")]
    [InlineData("100.127.255.254")]
    [InlineData("127.0.0.1")]
    [InlineData("169.254.169.254")]
    [InlineData("172.16.0.1")]
    [InlineData("172.31.255.254")]
    [InlineData("192.168.1.5")]
    [InlineData("::")]
    [InlineData("::1")]
    [InlineData("fc00::1")]
    [InlineData("fd12:3456::1")]
    [InlineData("fe80::1")]
    [InlineData("febf::1")]
    [InlineData("::ffff:10.0.0.1")]
    [InlineData("224.0.0.251")]
    [InlineData("239.255.255.250")]
    [InlineData("255.255.255.255")]
    [InlineData("64:ff9b::a00:1")]
    [InlineData("64:ff9b::c0a8:105")]
    [InlineData("2002:c0a8:105::1")]
    [InlineData("2002:a00:1::")]
    public void An_address_inside_a_home_network_is_private(string address)
    {
        Assert.True(new AnswerAddress(IPAddress.Parse(address)).IsPrivate);
    }

    [Theory]
    [InlineData("1.1.1.1")]
    [InlineData("100.63.255.255")]
    [InlineData("100.128.0.0")]
    [InlineData("172.15.255.255")]
    [InlineData("172.32.0.0")]
    [InlineData("192.0.2.10")]
    [InlineData("192.169.0.1")]
    [InlineData("2001:db8::1")]
    [InlineData("::ffff:192.0.2.10")]
    [InlineData("223.255.255.255")]
    [InlineData("64:ff9b::c000:20a")]
    [InlineData("2002:c000:20a::1")]
    [InlineData("64:ff9c::a00:1")]
    public void A_public_address_is_not(string address)
    {
        Assert.False(new AnswerAddress(IPAddress.Parse(address)).IsPrivate);
    }

    [Fact]
    public void An_ipv4_mapped_address_is_unmapped()
    {
        Assert.Equal(IPAddress.Parse("10.0.0.1"), new AnswerAddress(IPAddress.Parse("::ffff:10.0.0.1")).Address);
        Assert.Equal(IPAddress.Parse("2001:db8::1"), new AnswerAddress(IPAddress.Parse("2001:db8::1")).Address);
    }
}
