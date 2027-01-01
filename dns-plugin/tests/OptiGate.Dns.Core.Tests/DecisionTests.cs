using System.Net;

namespace OptiGate.Dns.Core.Tests;

public sealed class DecisionTests
{
    [Fact]
    public void The_https_strip_is_not_a_block_the_report_counts()
    {
        Assert.False(Decision.NoData.CountsAsBlock);
    }

    [Fact]
    public void A_block_counts_with_or_without_a_report_reason()
    {
        Assert.True(Decision.Block(null, "dns_hard_deny", null, null).CountsAsBlock);
        Assert.True(Decision.Block(IPAddress.Parse("192.168.1.200"), null, null, null).CountsAsBlock);
    }

    [Fact]
    public void An_nxdomain_counts_as_a_block()
    {
        Assert.True(Decision.NxDomain.CountsAsBlock);
    }

    [Fact]
    public void A_categorys_empty_answer_counts_because_it_carries_a_reason()
    {
        Assert.True(Decision.CategoryAnswer(DecisionKind.NoData, 7).CountsAsBlock);
    }

    [Fact]
    public void A_servfail_without_a_reason_is_not_a_block()
    {
        Assert.False(Decision.ServFail.CountsAsBlock);
        Assert.False(default(Decision).CountsAsBlock);
    }

    [Fact]
    public void An_answer_that_lets_the_lookup_through_is_not_a_block()
    {
        Assert.False(Decision.Allow.CountsAsBlock);
        Assert.False(Decision.AllowBypass.CountsAsBlock);
        Assert.False(Decision.SafeSearch("forcesafesearch.google.com").CountsAsBlock);
        Assert.False(Decision.Local(IPAddress.Parse("192.168.1.60")).CountsAsBlock);
    }
}
