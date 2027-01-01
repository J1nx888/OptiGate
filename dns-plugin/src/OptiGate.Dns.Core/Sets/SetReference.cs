namespace OptiGate.Dns.Core;

/// <summary>A hashed set file a policy needs: its name (category-3) and the version its header must carry.</summary>
public readonly record struct SetReference(string Name, long Version);
