namespace OptiGate.Dns.Core;

/// <summary>What an explanation's item was to the decision.</summary>
public enum ExplainRole
{
    /// <summary>It made the decision; the decision's reason, category or list comes from it.</summary>
    Decided,

    /// <summary>It made the same decision too.</summary>
    Also,

    /// <summary>A category hit a bypass lifted (a category that yields to one).</summary>
    Lifted,

    /// <summary>A category entry covering the name whose exception spares this client.</summary>
    Spared,

    /// <summary>A filter-list exception that kept the lists from blocking.</summary>
    Exception,

    /// <summary>A filter-list rule that matched but lost: a block an exception beat, or an exception an important block beat.</summary>
    Overruled,

    /// <summary>A SafeSearch host whose rewrite doesn't apply to this client.</summary>
    SafeSearchOff,

    /// <summary>A filter-list rule a $badfilter cancelled; the item's By names the list holding that $badfilter.</summary>
    Cancelled,

    /// <summary>A filter list's custom answer an exception turned off; the item's By names the list holding the exception.</summary>
    TurnedOff,

    /// <summary>A custom answer from a list that isn't the household's own, while the rewrite scope is Own.</summary>
    OutOfScope,
}
