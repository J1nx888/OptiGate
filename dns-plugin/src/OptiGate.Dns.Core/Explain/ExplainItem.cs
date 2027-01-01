namespace OptiGate.Dns.Core;

/// <summary>
/// One thing that matched the query, and what it was to the decision. By names the list whose $badfilter cancelled it
/// (Cancelled), or whose exception turned its custom answer off (TurnedOff).
/// </summary>
public sealed record ExplainItem(ExplainRole Role, ExplainSource Source, long? By = null);
