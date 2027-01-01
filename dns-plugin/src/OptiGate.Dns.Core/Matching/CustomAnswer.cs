using System.Globalization;
using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// A .rules line's rewrite value, "RCODE;TYPE;VALUE" exactly as common/filterlist_parser.py's Rewrite.canonical() writes
/// it: a response code (NXDOMAIN, REFUSED, SERVFAIL), an empty answer (NOERROR;;), an alias (CNAME) or one record.
/// </summary>
public sealed class CustomAnswer
{
    public const string NoError = "NOERROR";

    static readonly string[] Codes = [NoError, "NXDOMAIN", "REFUSED", "SERVFAIL"];

    static readonly Dictionary<string, QueryType> RecordTypes = new(StringComparer.Ordinal)
    {
        ["A"] = QueryType.A,
        ["AAAA"] = QueryType.AAAA,
        ["CNAME"] = QueryType.CNAME,
        ["MX"] = QueryType.MX,
        ["TXT"] = QueryType.TXT,
        ["PTR"] = QueryType.PTR,
        ["SRV"] = QueryType.SRV,
    };

    const int MaxNumber = 65535;
    const int MxNumbers = 1;
    const int SrvNumbers = 3;

    CustomAnswer(string text, string code, AnswerRecord? record)
    {
        Text = text;
        Code = code;
        Record = record;
        IsNullAddress = record is { Type: QueryType.A or QueryType.AAAA } address
            && IPAddress.Parse(address.Value).Equals(address.Type == QueryType.A ? IPAddress.Any : IPAddress.IPv6Any);
        BlocksLike = code != NoError || record is null || IsNullAddress;
    }

    /// <summary>The value as the rules file writes it; an exception turns off the answers with exactly this text.</summary>
    public string Text { get; }

    /// <summary>NOERROR, NXDOMAIN, REFUSED or SERVFAIL.</summary>
    public string Code { get; }

    /// <summary>The answer's record (a CNAME is the alias), or null for a response code or an empty answer.</summary>
    public AnswerRecord? Record { get; }

    /// <summary>A CNAME answer's target.</summary>
    public string? Alias => Record is { Type: QueryType.CNAME } record ? record.Value : null;

    /// <summary>
    /// A response code, an empty answer, 0.0.0.0 or ::: an answer that blocks, which applies from every list whatever the
    /// rewrite scope.
    /// </summary>
    public bool BlocksLike { get; }

    /// <summary>An A 0.0.0.0 or AAAA :: answer: a block.</summary>
    public bool IsNullAddress { get; }

    /// <summary>The value read, or null when it isn't written exactly as the controller writes one.</summary>
    public static CustomAnswer? Parse(string text)
    {
        string[] parts = text.Split(';', 3);

        if (parts.Length != 3 || !Codes.Contains(parts[0], StringComparer.Ordinal))
            return null;

        if (parts[1].Length == 0)
            return parts[2].Length == 0 ? new CustomAnswer(text, parts[0], null) : null;

        if (parts[0] != NoError || !RecordTypes.TryGetValue(parts[1], out QueryType type) || !Fits(type, parts[2]))
            return null;

        return new CustomAnswer(text, NoError, new AnswerRecord(type, parts[2]));
    }

    static bool Fits(QueryType type, string value) => type switch
    {
        QueryType.A => WrittenAddress.Parse(value) is { AddressFamily: System.Net.Sockets.AddressFamily.InterNetwork },
        QueryType.AAAA => WrittenAddress.Parse(value) is { AddressFamily: System.Net.Sockets.AddressFamily.InterNetworkV6 },
        QueryType.CNAME or QueryType.PTR => RuleNames.IsName(value),
        QueryType.MX => Numbered(value, MxNumbers),
        QueryType.SRV => Numbered(value, SrvNumbers),
        _ => value.Length > 0,
    };

    // "<n> ... <name>": numbers 0-65535 without leading zeros, then a name.
    static bool Numbered(string value, int numbers)
    {
        string[] parts = value.Split(' ');

        if (parts.Length != numbers + 1 || !RuleNames.IsName(parts[^1]))
            return false;

        return parts[..^1].All(part =>
            int.TryParse(part, NumberStyles.None, CultureInfo.InvariantCulture, out int number)
            && number <= MaxNumber
            && number.ToString(CultureInfo.InvariantCulture) == part);
    }
}
