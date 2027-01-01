using System.Net;

namespace OptiGate.Dns.Core.Tests;

/// <summary>Steps 6 and 7, pinned before section 07 adds the category hits that use them.</summary>
public sealed class QueryMatchesTests
{
    static readonly IPAddress BlockPage = IPAddress.Parse("192.168.1.200");

    [Fact]
    public void The_category_is_named_only_when_every_hard_match_is_a_category()
    {
        QueryMatches categories = new();
        categories.AddHard(new BlockMatch(false, "dns_category_deny", 3));
        categories.AddHard(new BlockMatch(true, "dns_category_deny", 5));

        Assert.Equal(Decision.Block(BlockPage, "dns_category_deny", 3, null), categories.HardBlock(BlockPage));

        QueryMatches mixed = new();
        mixed.AddHard(new BlockMatch(false, "dns_hard_deny", null));
        mixed.AddHard(new BlockMatch(false, "dns_category_deny", 3));

        Assert.Equal(Decision.Block(null, "dns_hard_deny", null, null), mixed.HardBlock(null));
    }

    [Fact]
    public void The_first_rules_own_address_replaces_the_policys_even_when_the_policy_has_none()
    {
        IPAddress signIn = IPAddress.Parse("192.0.2.1");
        QueryMatches matches = new();
        matches.AddHard(new BlockMatch(true, null, null, Address: signIn));
        matches.AddHard(new BlockMatch(true, "dns_hard_deny", null));

        Assert.Equal(Decision.Block(signIn, null, null, null), matches.HardBlock(BlockPage));
        Assert.Equal(Decision.Block(signIn, null, null, null), matches.HardBlock(null));
    }

    [Fact]
    public void A_soft_block_never_shows_the_block_page()
    {
        QueryMatches matches = new();
        matches.AddSoft(new BlockMatch(true, "dns_category_deny", 7));

        Assert.Equal(Decision.Block(null, "dns_category_deny", 7, null), matches.SoftBlock());
    }
}
