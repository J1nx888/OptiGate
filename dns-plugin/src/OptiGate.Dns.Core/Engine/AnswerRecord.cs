namespace OptiGate.Dns.Core;

/// <summary>
/// One record of a filter list's custom answer: its type and its value as the rules file writes it (an address for A and
/// AAAA, a name for PTR, "&lt;preference&gt; &lt;name&gt;" for MX, "&lt;priority&gt; &lt;weight&gt; &lt;port&gt; &lt;name&gt;" for SRV, the
/// text for TXT).
/// </summary>
public readonly record struct AnswerRecord(QueryType Type, string Value)
{
    /// <summary>"TYPE value", as the contract fixture and the explain answer write a record.</summary>
    public override string ToString() => $"{Type} {Value}";
}
