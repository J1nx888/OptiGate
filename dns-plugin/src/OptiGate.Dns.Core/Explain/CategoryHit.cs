namespace OptiGate.Dns.Core;

/// <summary>
/// For an explanation: a category entry covering a name. Soft: the category yields to a bypass. Spared: the entry's
/// exception spares the client, and no other entry of the category hits.
/// </summary>
internal readonly record struct CategoryHit(CategorySource Source, bool Soft, bool Spared);
