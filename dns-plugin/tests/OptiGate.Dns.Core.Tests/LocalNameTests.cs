using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

/// <summary>Decision order step 9: the local-name index, and where the step sits in Decide.</summary>
public sealed class LocalNameTests
{
    static readonly IPAddress Kid = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Printer = IPAddress.Parse("192.168.1.50");
    static readonly IPAddress Nas = IPAddress.Parse("192.168.1.60");

    static readonly string Household = LocalNames(
        LocalAddress("printer.home", "192.168.1.50"),
        LocalAlias("*.lab.home", "nas.home"),
        LocalAddress("nas.home", "192.168.1.60"),
        LocalAlias("*.b.lab.home", "printer.home"),
        LocalAddress("exact.lab.home", "192.168.1.61"));

    [Fact]
    public void An_exact_name_answers_with_its_address_for_every_query_type()
    {
        PolicyEngine engine = EngineWithLocalNames(Household);

        Assert.Equal(Decision.Local(Printer), engine.Decide(Teen, "printer.home", QueryType.A));
        Assert.Equal(Decision.Local(Printer), engine.Decide(Teen, "Printer.Home.", QueryType.AAAA));
        Assert.Equal(Decision.Local(Printer), engine.Decide(IPAddress.Parse("192.168.1.99"), "printer.home", QueryType.Other));
    }

    [Fact]
    public void A_wildcard_answers_every_name_below_its_suffix_but_not_the_suffix()
    {
        PolicyEngine engine = EngineWithLocalNames(Household);

        Assert.Equal(Decision.Local("nas.home"), engine.Decide(Teen, "x.lab.home", QueryType.A));
        Assert.Equal(Decision.Local("nas.home"), engine.Decide(Teen, "a.c.lab.home", QueryType.A));
        Assert.Equal(Decision.Allow, engine.Decide(Teen, "lab.home", QueryType.A));
    }

    [Fact]
    public void An_exact_entry_beats_a_wildcard_and_the_nearest_wildcard_wins()
    {
        PolicyEngine engine = EngineWithLocalNames(Household);

        Assert.Equal(Decision.Local(IPAddress.Parse("192.168.1.61")), engine.Decide(Teen, "exact.lab.home", QueryType.A));
        Assert.Equal(Decision.Local("printer.home"), engine.Decide(Teen, "x.b.lab.home", QueryType.A));
        Assert.Equal(Decision.Local("nas.home"), engine.Decide(Teen, "b.lab.home", QueryType.A));
    }

    [Fact]
    public void The_first_entry_for_a_repeated_name_wins()
    {
        PolicyEngine engine = EngineWithLocalNames(LocalNames(LocalAddress("optigate.home", BlockPageIp), LocalAddress("optigate.home", "192.168.1.9")));

        Assert.Equal(Decision.Local(IPAddress.Parse(BlockPageIp)), engine.Decide(Teen, "optigate.home", QueryType.A));
    }

    [Fact]
    public void A_deny_and_the_https_strip_beat_a_local_name_and_a_local_name_beats_a_bypass()
    {
        PolicyEngine engine = EngineWithLocalNames(
            Household,
            Deny(Suffix("printer.home"), JsonList("192.168.1.10"), blockPage: true, report: "dns_hard_deny"),
            StripHttps(Suffix("printer.home")),
            Bypass(Exact("nas.home")));

        Assert.Equal(DecisionKind.Block, engine.Decide(Kid, "printer.home", QueryType.A).Kind);
        Assert.Equal(Decision.NoData, engine.Decide(Teen, "printer.home", QueryType.HTTPS));
        Assert.Equal(Decision.Local(Printer), engine.Decide(Teen, "printer.home", QueryType.A));
        Assert.Equal(Decision.Local(Nas), engine.Decide(Teen, "nas.home", QueryType.A));
    }

    [Fact]
    public void The_box_and_a_missing_policy_get_no_local_answer()
    {
        PolicyEngine engine = EngineWithLocalNames(Household);

        Assert.Equal(Decision.AllowBypass, engine.Decide(IPAddress.Loopback, "printer.home", QueryType.A));
        Assert.Equal(Decision.AllowBypass, engine.Decide(IPAddress.Any, "printer.home", QueryType.A));
        Assert.Equal(Decision.ServFail, PolicyEngine.NoPolicy.Decide(Teen, "printer.home", QueryType.A));
    }

    [Fact]
    public void LocalName_is_the_same_lookup_without_a_client()
    {
        PolicyEngine engine = EngineWithLocalNames(Household, Deny(Suffix("nas.home")));

        Assert.Equal(Decision.Local(Nas), engine.LocalName("NAS.home."));
        Assert.Equal(Decision.Local("nas.home"), engine.LocalName("x.lab.home"));
        Assert.Null(engine.LocalName("lab.home"));
        Assert.Null(PolicyEngine.NoPolicy.LocalName("printer.home"));
    }

    [Fact]
    public void A_local_decision_holds_an_ipv4_address_or_a_target()
    {
        Assert.Throws<ArgumentException>(() => Decision.Local(IPAddress.IPv6Loopback));
        Assert.Throws<ArgumentException>(() => Decision.Local(""));

        Decision alias = Decision.Local("nas.home");
        Assert.Equal((DecisionKind.Local, "nas.home", (IPAddress?)null), (alias.Kind, alias.Target, alias.Address));
    }
}
