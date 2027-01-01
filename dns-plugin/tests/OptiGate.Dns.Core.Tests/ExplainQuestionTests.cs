using System.Net;

namespace OptiGate.Dns.Core.Tests;

public sealed class ExplainQuestionTests
{
    const string Zone = ExplainQuestion.Zone;

    [Theory]
    [InlineData("a", QueryType.A)]
    [InlineData("aaaa", QueryType.AAAA)]
    [InlineData("txt", QueryType.TXT)]
    [InlineData("https", QueryType.HTTPS)]
    [InlineData("other", QueryType.Other)]
    [InlineData("mx", QueryType.MX)]
    [InlineData("type64", (QueryType)64)]
    public void A_question_names_the_name_the_type_and_the_client(string label, QueryType type)
    {
        ExplainQuestion? question = ExplainQuestion.Parse($"www.ads.example.{label}.192-168-1-30.{Zone}");

        Assert.NotNull(question);
        Assert.Equal("www.ads.example", question.Name);
        Assert.Equal(type, question.Type);
        Assert.Equal(IPAddress.Parse("192.168.1.30"), question.Client);
        Assert.Equal("192.168.1.30", question.ClientName);
        Assert.Equal(label.ToUpperInvariant(), question.TypeName);
    }

    [Fact]
    public void An_unknown_client_is_checked_as_the_broadcast_address()
    {
        ExplainQuestion? question = ExplainQuestion.Parse($"example.com.a.unknown.{Zone}");

        Assert.NotNull(question);
        Assert.True(question.IsUnknownClient);
        Assert.Equal(IPAddress.Broadcast, question.Client);
        Assert.Equal("unknown", question.ClientName);
    }

    [Theory]
    [InlineData("example.com.a.192-168-1-30.optigate-probe.home.arpa")]
    [InlineData("a.192-168-1-30." + Zone)]
    [InlineData("example..com.a.192-168-1-30." + Zone)]
    [InlineData("example.com.type015.192-168-1-30." + Zone)]
    [InlineData("example.com.type1.192-168-1-30." + Zone)]
    [InlineData("example.com.a.192-168-001-030." + Zone)]
    [InlineData("example.com.a.192-168-1." + Zone)]
    [InlineData("example.com.a.fe80--1." + Zone)]
    public void Anything_else_is_no_question(string name)
    {
        Assert.Null(ExplainQuestion.Parse(name));
    }

    [Fact]
    public void Only_names_under_the_zone_are_under_it()
    {
        Assert.True(ExplainQuestion.IsUnder($"x.a.unknown.{Zone}"));
        Assert.False(ExplainQuestion.IsUnder(Zone));
        Assert.False(ExplainQuestion.IsUnder("optigate-probe.home.arpa"));
    }
}
