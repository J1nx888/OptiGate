using System.Net;
using System.Net.Sockets;

namespace OptiGate.Dns.Core;

/// <summary>
/// One line of a filter list's .rules file: an exception (Allow) or a block, $important or not, of a kind (a (?i) regex,
/// an answer address, a name and its subdomains, or that name only), with its options. Line is its line number in the
/// file. Identity is the line's text without its badfilter key: a $badfilter line in any list cancels the lines that
/// share it.
/// </summary>
public sealed record FilterListRule(int Line, bool Allow, bool Important, FilterListRuleKind Kind, string Value, RuleModifiers Modifiers, string Identity)
{
    const string Badfilter = "badfilter";

    public bool IsAddress => Kind == FilterListRuleKind.Address;

    /// <summary>
    /// One "&lt;A|B&gt;&lt;!?&gt; TAB &lt;kind&gt; TAB value [TAB key=value]..." line; null for anything else. A
    /// version 1 file (keyed false) holds only R and I lines, IPv4 addresses and no options.
    /// </summary>
    internal static FilterListRule? Parse(string text, int line, bool keyed)
    {
        string[] fields = text.Split('\t');

        if (fields.Length < 3 || fields[2].Length == 0 || (!keyed && fields.Length != 3))
            return null;

        (bool Allow, bool Important)? flags = fields[0] switch
        {
            "A" => (true, false),
            "A!" => (true, true),
            "B" => (false, false),
            "B!" => (false, true),
            _ => null,
        };

        FilterListRuleKind? kind = fields[1] switch
        {
            "R" => FilterListRuleKind.Regex,
            "I" => FilterListRuleKind.Address,
            "S" when keyed => FilterListRuleKind.Suffix,
            "E" when keyed => FilterListRuleKind.Exact,
            _ => null,
        };

        if (flags is not (bool allow, bool important) || kind is not FilterListRuleKind known || !ValueFits(known, fields[2], keyed))
            return null;

        if (RuleModifiers.Parse(fields.AsSpan(3), known, allow) is not RuleModifiers modifiers)
            return null;

        string identity = string.Join('\t', fields.Where(field => field != Badfilter));

        return new FilterListRule(line, allow, important, known, fields[2], modifiers, identity);
    }

    static bool ValueFits(FilterListRuleKind kind, string value, bool keyed) => kind switch
    {
        FilterListRuleKind.Regex => value.StartsWith("(?i)", StringComparison.Ordinal),
        FilterListRuleKind.Address => WrittenAddress.Parse(value) is IPAddress address
            && (keyed || address.AddressFamily == AddressFamily.InterNetwork),
        _ => RuleNames.IsName(value),
    };
}
