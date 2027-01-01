using System.Net;
using static OptiGate.Dns.Core.Tests.TestPolicy;

namespace OptiGate.Dns.Core.Tests;

public sealed class SafeSearchIndexTests
{
    static readonly IPAddress Kid = IPAddress.Parse("192.168.1.10");
    static readonly IPAddress Teen = IPAddress.Parse("192.168.1.30");
    static readonly IPAddress Stranger = IPAddress.Parse("192.168.1.99");

    static SafeSearchIndex Index(string safeSearch) => new(PolicySnapshot.Parse(WithSafeSearch(Json([]), safeSearch)).SafeSearch);

    [Fact]
    public void Only_the_exact_hosts_are_rewritten()
    {
        SafeSearchIndex index = Index(SafeSearchBlock(householdDefault: true));

        Assert.Equal("forcesafesearch.google.com", index.TargetFor(Kid, "www.google.com"));
        Assert.Equal("restrictmoderate.youtube.com", index.TargetFor(Kid, "www.youtube.com"));
        Assert.Null(index.TargetFor(Kid, "images.google.com"));
        Assert.Null(index.TargetFor(Kid, "google.com"));
        Assert.Null(index.TargetFor(Kid, "www.google.com.example"));
        Assert.Null(index.TargetFor(Kid, "maps.www.google.com"));
    }

    [Fact]
    public void A_persons_choice_beats_the_household_switch()
    {
        SafeSearchIndex householdOff = Index(SafeSearchBlock(on: JsonList("192.168.1.10")));
        SafeSearchIndex householdOn = Index(SafeSearchBlock(householdDefault: true, off: JsonList("192.168.1.30")));

        Assert.NotNull(householdOff.TargetFor(Kid, "www.google.com"));
        Assert.Null(householdOff.TargetFor(Teen, "www.google.com"));
        Assert.Null(householdOff.TargetFor(Stranger, "www.google.com"));
        Assert.Null(householdOn.TargetFor(Teen, "www.google.com"));
        Assert.NotNull(householdOn.TargetFor(Kid, "www.google.com"));
        Assert.NotNull(householdOn.TargetFor(Stranger, "www.google.com"));
    }

    [Fact]
    public void On_wins_for_a_client_in_both_lists()
    {
        SafeSearchIndex index = Index(SafeSearchBlock(on: JsonList("192.168.1.10"), off: JsonList("192.168.1.10")));

        Assert.NotNull(index.TargetFor(Kid, "www.google.com"));
    }

    [Fact]
    public void The_empty_index_rewrites_nothing()
    {
        Assert.Null(SafeSearchIndex.Empty.TargetFor(Kid, "www.google.com"));
    }
}
