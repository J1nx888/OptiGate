using System.Net;

namespace OptiGate.Dns.Core.Tests;

public sealed class ExplainAnswerTests
{
    static readonly ExplainQuestion Question = new("www.ads.example", QueryType.A, IPAddress.Parse("192.168.1.30"));

    [Fact]
    public void The_question_and_the_decision_come_first_then_each_item()
    {
        Explanation explanation = new(
            Decision.Block(null, FilterListIndex.Reason, null, 2),
            DecisionStep.FilterLists,
            [
                new ExplainItem(ExplainRole.Decided, new ListEntrySource(2, 9, "ads.example", 0)),
                new ExplainItem(ExplainRole.Overruled, new ListLineSource(3, 4, 7, "(?i)ads")),
            ]);

        ExplainAnswer answer = ExplainAnswer.For(Question, "abc", explanation);

        Assert.Equal(
            [
                "v=1", "policy=abc", "name=www.ads.example", "qtype=A", "client=192.168.1.30", "kind=block", "step=11",
                "reason=dns_native_filter_deny", "list=2",
                "item=decided", "list=2", "version=9", "entry=ads.example", "flags=0",
                "item=overruled", "list=3", "version=4", "line=7", "text=(?i)ads",
            ],
            answer.Strings);
    }

    [Fact]
    public void A_value_is_escaped_to_printable_ascii()
    {
        Explanation explanation = new(Decision.Allow, DecisionStep.Normal, [new ExplainItem(ExplainRole.Exception, new ListLineSource(1, 1, 2, "a b%c\té"))]);

        IReadOnlyList<string> strings = ExplainAnswer.For(Question, null, explanation).Strings;

        Assert.Contains("policy=none", strings);
        Assert.Contains("text=a%20b%25c%09%C3%A9", strings);
    }

    [Fact]
    public void A_long_value_goes_on_in_strings_that_start_with_a_plus()
    {
        string text = new('x', 600);
        Explanation explanation = new(Decision.Allow, DecisionStep.Normal, [new ExplainItem(ExplainRole.Exception, new ListLineSource(1, 1, 2, text))]);

        List<string> strings = [.. ExplainAnswer.For(Question, "v", explanation).Strings];
        int start = strings.IndexOf(strings.First(item => item.StartsWith("text=", StringComparison.Ordinal)));

        Assert.All(strings, item => Assert.True(item.Length <= 255));
        Assert.Equal(255, strings[start].Length);
        Assert.StartsWith("+", strings[start + 1]);
        Assert.StartsWith("+", strings[start + 2]);
        Assert.Equal("text=" + text, strings[start] + strings[start + 1][1..] + strings[start + 2][1..]);
    }

    [Fact]
    public void Items_past_the_limit_are_counted_not_written()
    {
        List<ExplainItem> items = [.. Enumerable.Range(1, ExplainAnswer.MaxItems + 3).Select(line => new ExplainItem(ExplainRole.Exception, new ListLineSource(1, 1, line, "r")))];

        IReadOnlyList<string> strings = ExplainAnswer.For(Question, "v", new Explanation(Decision.Allow, DecisionStep.Normal, items)).Strings;

        Assert.Equal(ExplainAnswer.MaxItems, strings.Count(item => item.StartsWith("item=", StringComparison.Ordinal)));
        Assert.Equal("truncated=3", strings[^1]);
    }

    [Fact]
    public void A_failure_names_its_error()
    {
        Assert.Equal(["v=1", "error=bad_question"], ExplainAnswer.Failure(ExplainAnswer.BadQuestion).Strings);
    }

    [Fact]
    public void A_rewrite_writes_its_records_and_an_item_names_the_list_behind_it()
    {
        Explanation explanation = new(
            Decision.Rewrite(1, null, [new AnswerRecord(QueryType.A, "192.168.1.60"), new AnswerRecord(QueryType.A, "192.168.1.61")]),
            DecisionStep.FilterLists,
            [new ExplainItem(ExplainRole.TurnedOff, new ListLineSource(1, 7, 3, "x"), 2)]);

        IReadOnlyList<string> strings = ExplainAnswer.For(Question, "abc", explanation).Strings;

        Assert.Equal(
            ["kind=rewrite", "step=11", "reason=dns_filter_rewrite", "list=1", "record=A%20192.168.1.60", "record=A%20192.168.1.61",
             "item=turned_off", "list=1", "version=7", "line=3", "text=x", "by=2"],
            strings.Skip(5));
    }
}
