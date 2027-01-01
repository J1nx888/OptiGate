namespace OptiGate.Dns.Core;

/// <summary>
/// PolicyEngine.Explain's result: the decision Decide gives for the same query, the step of the decision order that made
/// it, and what matched: the deciding sources first (Decided, then Also), then the notes.
/// </summary>
public sealed record Explanation(Decision Decision, DecisionStep Step, IReadOnlyList<ExplainItem> Items)
{
    /// <summary>An explanation whose deciding sources come first, the first one as Decided and the rest as Also, then its notes.</summary>
    internal static Explanation Of(Decision decision, DecisionStep step, IEnumerable<ExplainSource> deciding, IEnumerable<ExplainItem> notes)
    {
        List<ExplainItem> items =
        [
            .. deciding.Select((source, index) => new ExplainItem(index == 0 ? ExplainRole.Decided : ExplainRole.Also, source)),
            .. notes,
        ];

        return new Explanation(decision, step, items);
    }
}
