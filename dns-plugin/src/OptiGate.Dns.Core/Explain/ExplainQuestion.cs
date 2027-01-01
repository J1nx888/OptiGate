using System.Net;
using System.Net.Sockets;

namespace OptiGate.Dns.Core;

/// <summary>
/// The question an explain query's name asks (docs/backend/dns-plugin.md, "Explain query"):
/// "&lt;name&gt;.&lt;type&gt;.&lt;client&gt;.explain.optigate-probe.home.arpa", the name to check, its query type (a, aaaa, cname,
/// mx, ptr, srv, txt, https, type&lt;n&gt; for any other wire number, or other) and the client: an IPv4 address with dashes for
/// its dots, or "unknown", a device OptiGate doesn't know, checked as 255.255.255.255, which no device has.
/// </summary>
public sealed record ExplainQuestion(string Name, QueryType Type, IPAddress Client)
{
    public const string Zone = "explain.optigate-probe.home.arpa";

    public const string UnknownClientLabel = "unknown";

    // The name, the type and the client.
    const int MinLabels = 3;

    static readonly Dictionary<string, QueryType> TypeLabels = new(StringComparer.Ordinal)
    {
        ["a"] = QueryType.A,
        ["aaaa"] = QueryType.AAAA,
        ["cname"] = QueryType.CNAME,
        ["mx"] = QueryType.MX,
        ["ptr"] = QueryType.PTR,
        ["srv"] = QueryType.SRV,
        ["txt"] = QueryType.TXT,
        ["https"] = QueryType.HTTPS,
        ["other"] = QueryType.Other,
    };

    // type<n>: any other wire number, 1-65535, without leading zeros.
    const string NumberedTypePrefix = "type";
    const int MaxType = 65535;

    /// <summary>The address an unknown device is checked as: rules for every client apply to it, rules for listed devices don't.</summary>
    public static IPAddress UnknownClient { get; } = IPAddress.Broadcast;

    public bool IsUnknownClient => Client.Equals(UnknownClient);

    /// <summary>The query type as the answer writes it: its name in upper case (A, MX, OTHER), or TYPE&lt;n&gt;.</summary>
    public string TypeName => Enum.IsDefined(Type) ? Type.ToString().ToUpperInvariant() : $"TYPE{(ushort)Type}";

    /// <summary>The client as the answer writes it: its address, or "unknown".</summary>
    public string ClientName => IsUnknownClient ? UnknownClientLabel : Client.ToString();

    /// <summary>Whether a normalized query name (QueryName) is under the explain zone.</summary>
    public static bool IsUnder(string name) => name.EndsWith("." + Zone, StringComparison.Ordinal);

    /// <summary>The question a normalized query name asks; null when it isn't one.</summary>
    public static ExplainQuestion? Parse(string name)
    {
        if (!IsUnder(name))
            return null;

        string[] labels = name[..^(Zone.Length + 1)].Split('.');

        if (labels.Length < MinLabels || labels.Any(label => label.Length == 0))
            return null;

        IPAddress? client = ClientOf(labels[^1]);

        if (TypeOf(labels[^2]) is not QueryType type || client is null)
            return null;

        return new ExplainQuestion(string.Join('.', labels[..^2]), type, client);
    }

    // A named type's label, or type<n> for a number no name has; one spelling each ("type015", "type1" are refused).
    static QueryType? TypeOf(string label)
    {
        if (TypeLabels.TryGetValue(label, out QueryType named))
            return named;

        if (!label.StartsWith(NumberedTypePrefix, StringComparison.Ordinal))
            return null;

        string digits = label[NumberedTypePrefix.Length..];
        bool number = int.TryParse(digits, System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out int value)
            && value is >= 1 and <= MaxType
            && value.ToString(System.Globalization.CultureInfo.InvariantCulture) == digits;

        return number && !Enum.IsDefined((QueryType)value) ? (QueryType)value : null;
    }

    // One spelling per address: "192-168-001-030" is refused.
    static IPAddress? ClientOf(string label)
    {
        if (label == UnknownClientLabel)
            return UnknownClient;

        string dotted = label.Replace('-', '.');

        if (IPAddress.TryParse(dotted, out IPAddress? address) && address.AddressFamily == AddressFamily.InterNetwork && address.ToString() == dotted)
            return address;

        return null;
    }
}
