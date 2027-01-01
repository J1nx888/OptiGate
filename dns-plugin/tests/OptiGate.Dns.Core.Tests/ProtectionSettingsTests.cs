using System.Text.Json.Nodes;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class ProtectionSettingsTests
{
    static ProtectionSettings Parsed(bool aaaaFilter, bool rebinding, params string[] allowed)
    {
        string json = Mutated(policy => policy["protections"] = new JsonObject
        {
            ["aaaa_filter"] = aaaaFilter,
            ["rebinding"] = rebinding,
            ["rebinding_allowed"] = new JsonArray(allowed.Select(name => (JsonNode?)name).ToArray()),
        });

        return PolicySnapshot.Parse(json).Protections;
    }

    [Fact]
    public void The_example_policy_has_every_protection_off()
    {
        ProtectionSettings protections = PolicySnapshot.Parse(Example).Protections;

        Assert.False(protections.AaaaFilter);
        Assert.False(protections.Rebinding);
        Assert.False(protections.AllowsPrivateAnswers("plex.direct"));
    }

    [Fact]
    public void Protections_are_read_from_the_policy()
    {
        ProtectionSettings protections = Parsed(true, true, "home.arpa", "plex.direct");

        Assert.True(protections.AaaaFilter);
        Assert.True(protections.Rebinding);
        Assert.True(protections.AllowsPrivateAnswers("nas.home.arpa"));
    }

    [Theory]
    [InlineData("plex.direct", true)]
    [InlineData("abc.plex.direct", true)]
    [InlineData("a.b.plex.direct", true)]
    [InlineData("notplex.direct", false)]
    [InlineData("direct", false)]
    [InlineData("plex.direct.evil.example", false)]
    public void An_exception_covers_its_name_and_the_names_under_it(string name, bool allowed)
    {
        Assert.Equal(allowed, Parsed(false, true, "plex.direct").AllowsPrivateAnswers(name));
    }
}
