using System.Globalization;
using System.Text;

namespace OptiGate.Dns.Core;

/// <summary>
/// The explain query's TXT answer (docs/backend/dns-plugin.md, "Explain query"): character-strings "key=value" in a fixed
/// order, the question and the decision first, then each item from its "item=&lt;role&gt;" on. A value is UTF-8 with every
/// byte outside "!" to "~", and "%" itself, written as %XX, so a string is printable ASCII; a string over 255 bytes goes
/// on in strings that start with "+". At most MaxItems items are written, and "truncated=&lt;n&gt;" counts the rest.
/// </summary>
public sealed class ExplainAnswer
{
    public const string FormatVersion = "1";

    public const int MaxItems = 24;

    public const string BadQuestion = "bad_question";

    public const string Failed = "failed";

    // A TXT character-string's limit (RFC 1035, 3.3.14).
    const int MaxStringLength = 255;

    const string Continuation = "+";

    readonly List<string> _strings = [];

    ExplainAnswer()
    {
        Add("v", FormatVersion);
    }

    /// <summary>The TXT record's character-strings, in order.</summary>
    public IReadOnlyList<string> Strings => _strings;

    /// <summary>The answer for a question that the engine with this policy version (null: none loaded) explained.</summary>
    public static ExplainAnswer For(ExplainQuestion question, string? policyVersion, Explanation explanation)
    {
        ExplainAnswer answer = new();

        answer.Add("policy", policyVersion ?? "none");
        answer.Add("name", question.Name);
        answer.Add("qtype", question.TypeName);
        answer.Add("client", question.ClientName);
        answer.Add("kind", KindName(explanation.Decision.Kind));
        answer.Add("step", ((int)explanation.Step).ToString(CultureInfo.InvariantCulture));
        answer.AddDecision(explanation.Decision);

        foreach (ExplainItem item in explanation.Items.Take(MaxItems))
            answer.AddItem(item);

        if (explanation.Items.Count > MaxItems)
            answer.Add("truncated", (explanation.Items.Count - MaxItems).ToString(CultureInfo.InvariantCulture));

        return answer;
    }

    /// <summary>The answer for an explain query that has no explanation: BadQuestion or Failed.</summary>
    public static ExplainAnswer Failure(string error)
    {
        ExplainAnswer answer = new();
        answer.Add("error", error);

        return answer;
    }

    /// <summary>
    /// A role's name in the answer: decided, also, lifted, spared, exception, overruled, safesearch_off, cancelled,
    /// turned_off, out_of_scope.
    /// </summary>
    public static string RoleName(ExplainRole role) => role switch
    {
        ExplainRole.Decided => "decided",
        ExplainRole.Also => "also",
        ExplainRole.Lifted => "lifted",
        ExplainRole.Spared => "spared",
        ExplainRole.Exception => "exception",
        ExplainRole.Overruled => "overruled",
        ExplainRole.Cancelled => "cancelled",
        ExplainRole.TurnedOff => "turned_off",
        ExplainRole.OutOfScope => "out_of_scope",
        _ => "safesearch_off",
    };

    /// <summary>
    /// A decision kind's name in the answer, as the contract fixture writes it: allow, bypass, block, nodata, nxdomain,
    /// servfail, local, safesearch, refused, rewrite.
    /// </summary>
    public static string KindName(DecisionKind kind) => kind switch
    {
        DecisionKind.Allow => "allow",
        DecisionKind.AllowBypass => "bypass",
        DecisionKind.Block => "block",
        DecisionKind.NoData => "nodata",
        DecisionKind.NxDomain => "nxdomain",
        DecisionKind.Local => "local",
        DecisionKind.SafeSearch => "safesearch",
        DecisionKind.Refused => "refused",
        DecisionKind.Rewrite => "rewrite",
        _ => "servfail",
    };

    // The decision's own fields, each only when it has one; a block's address is the block page's, which block_page says.
    void AddDecision(Decision decision)
    {
        if (decision.Reason is string reason)
            Add("reason", reason);

        if (decision.BlockPage)
            Add("block_page", "1");

        if (decision.CategoryId is long category)
            Add("category", category.ToString(CultureInfo.InvariantCulture));

        if (decision.ListId is long list)
            Add("list", list.ToString(CultureInfo.InvariantCulture));

        if (decision.Address is not null && decision.Kind != DecisionKind.Block)
            Add("a", decision.Address.ToString());

        if (decision.Target is string target)
            Add("target", target);

        foreach (AnswerRecord record in decision.Records)
            Add("record", record.ToString());
    }

    void AddItem(ExplainItem item)
    {
        Add("item", RoleName(item.Role));

        foreach (KeyValuePair<string, string> field in item.Source.Fields())
            Add(field.Key, field.Value);

        if (item.By is long by)
            Add("by", by.ToString(CultureInfo.InvariantCulture));
    }

    // key=value with the value escaped, over as many strings as it takes.
    void Add(string key, string value)
    {
        string text = key + "=" + Escaped(value);
        int rest = MaxStringLength - Continuation.Length;

        _strings.Add(text.Length <= MaxStringLength ? text : text[..MaxStringLength]);

        for (int start = MaxStringLength; start < text.Length; start += rest)
            _strings.Add(Continuation + text[start..Math.Min(text.Length, start + rest)]);
    }

    static string Escaped(string value)
    {
        StringBuilder text = new(value.Length);

        foreach (byte character in Encoding.UTF8.GetBytes(value))
        {
            if (character is >= (byte)'!' and <= (byte)'~' && character != (byte)'%')
                text.Append((char)character);
            else
                text.Append('%').Append(character.ToString("X2", CultureInfo.InvariantCulture));
        }

        return text.ToString();
    }
}
