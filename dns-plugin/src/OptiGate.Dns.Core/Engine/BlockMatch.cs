using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// One deny rule or category hit: whether it asks for the block page, its Report reason, its category, how it is
/// answered (a category's CategoryRule.Answer; Block for a rule) and a rule's own PolicyRule.Address.
/// </summary>
internal readonly record struct BlockMatch(bool BlockPage, string? Reason, long? CategoryId, DecisionKind Answer = DecisionKind.Block, IPAddress? Address = null);
