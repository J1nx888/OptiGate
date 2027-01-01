namespace OptiGate.Dns.Core;

/// <summary>
/// FilterListIndex.Explain's result: the lists' decision (null when they don't block), the set entries or lines that
/// made it, and the rules that matched without deciding.
/// </summary>
internal sealed record FilterListExplanation(Decision? Decision, IReadOnlyList<ExplainSource> Deciding, IReadOnlyList<ExplainItem> Notes)
{
    public static FilterListExplanation None { get; } = new(null, [], []);
}
