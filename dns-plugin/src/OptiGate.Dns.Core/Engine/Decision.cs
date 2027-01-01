using System.Net;
using System.Net.Sockets;

namespace OptiGate.Dns.Core;

/// <summary>The engine's answer for one query. Build it with the static members; default(Decision) reads as ServFail.</summary>
public readonly record struct Decision
{
    Decision(DecisionKind kind, bool blockPage, string? reason, long? categoryId, long? listId, string? target, IPAddress? address)
    {
        Kind = kind;
        BlockPage = blockPage;
        Reason = reason;
        CategoryId = categoryId;
        ListId = listId;
        Target = target;
        Address = address;
    }

    public static Decision Allow { get; } = new(DecisionKind.Allow, false, null, null, null, null, null);

    public static Decision AllowBypass { get; } = new(DecisionKind.AllowBypass, false, null, null, null, null, null);

    public static Decision NoData { get; } = new(DecisionKind.NoData, false, null, null, null, null, null);

    public static Decision NxDomain { get; } = new(DecisionKind.NxDomain, false, null, null, null, null, null);

    public static Decision ServFail { get; } = new(DecisionKind.ServFail, false, null, null, null, null, null);

    public DecisionKind Kind { get; }

    /// <summary>Block only: answer A with Address (the block page) instead of 0.0.0.0.</summary>
    public bool BlockPage { get; }

    /// <summary>The access_log reason for the Report (a block's, a filter list's answer's); null means no event.</summary>
    public string? Reason { get; }

    public long? CategoryId { get; }

    public long? ListId { get; }

    /// <summary>Local, SafeSearch and a Rewrite alias: the CNAME target to answer with.</summary>
    public string? Target { get; }

    /// <summary>Rewrite only: the records of the query's type a filter list answers with (none: an empty answer).</summary>
    public IReadOnlyList<AnswerRecord> Records
    {
        get => _records ?? [];
        private init => _records = value;
    }

    /// <summary>
    /// Whether the Report's figures count the answer as a block. The HTTPS-record strip, a NoData with no Report reason,
    /// is not one: it answers one record type, and the name's own lookups go through.
    /// </summary>
    public bool CountsAsBlock => Kind switch
    {
        DecisionKind.Block or DecisionKind.NxDomain or DecisionKind.Refused => true,
        DecisionKind.NoData or DecisionKind.ServFail => Reason is not null,
        _ => false,
    };

    // Null in default(Decision), which reads as ServFail with no records.
    readonly IReadOnlyList<AnswerRecord>? _records;

    /// <summary>Equal kinds, fields and records (the records compared in order).</summary>
    public bool Equals(Decision other)
    {
        return Kind == other.Kind
            && BlockPage == other.BlockPage
            && Reason == other.Reason
            && CategoryId == other.CategoryId
            && ListId == other.ListId
            && Target == other.Target
            && Equals(Address, other.Address)
            && Records.SequenceEqual(other.Records);
    }

    public override int GetHashCode() => HashCode.Combine(Kind, BlockPage, Reason, CategoryId, ListId, Target, Address, Records.Count);

    /// <summary>Block with BlockPage: the page's IPv4. Local and SafeSearch: the A answer.</summary>
    public IPAddress? Address { get; }

    /// <summary>A block. blockPageAddress null means 0.0.0.0 / :: answers; otherwise A queries get it.</summary>
    public static Decision Block(IPAddress? blockPageAddress, string? reason, long? categoryId, long? listId)
    {
        return new Decision(DecisionKind.Block, blockPageAddress is not null, reason, categoryId, listId, null, blockPageAddress);
    }

    /// <summary>
    /// A filter list's block-like custom answer (FilterListIndex.Reason, the list): Block for 0.0.0.0 or ::, NoData for an
    /// empty answer, or the NxDomain, Refused or ServFail it names.
    /// </summary>
    public static Decision ListAnswer(CustomAnswer answer, long listId)
    {
        if (!answer.BlocksLike)
            throw new ArgumentException("Only a block-like custom answer is a list answer; the others are Rewrite.", nameof(answer));

        DecisionKind kind = answer.Code switch
        {
            "NXDOMAIN" => DecisionKind.NxDomain,
            "REFUSED" => DecisionKind.Refused,
            "SERVFAIL" => DecisionKind.ServFail,
            _ => answer.IsNullAddress ? DecisionKind.Block : DecisionKind.NoData,
        };

        return new Decision(kind, false, FilterListIndex.Reason, null, listId, null, null);
    }

    /// <summary>
    /// A category's answer other than the block (CategoryRule.Answer): NxDomain or NoData, with the category's Report
    /// reason and the category, and no block page.
    /// </summary>
    public static Decision CategoryAnswer(DecisionKind answer, long categoryId)
    {
        if (answer is not (DecisionKind.NxDomain or DecisionKind.NoData))
            throw new ArgumentException("A category answers NxDomain or NoData; a block is Block.", nameof(answer));

        return new Decision(answer, false, CategoryRule.Reason, categoryId, null, null, null);
    }

    /// <summary>A filter list's custom answer: an alias (a CNAME to alias) or the records of the query's type, possibly none.</summary>
    public static Decision Rewrite(long listId, string? alias, IReadOnlyList<AnswerRecord> records)
    {
        return new Decision(DecisionKind.Rewrite, false, FilterListIndex.RewriteReason, null, listId, alias, null) { Records = records };
    }

    /// <summary>A SafeSearch host: A and AAAA are answered as a CNAME to target, any other type gets an empty answer.</summary>
    public static Decision SafeSearch(string target)
    {
        ArgumentException.ThrowIfNullOrEmpty(target);

        return new Decision(DecisionKind.SafeSearch, false, null, null, null, target, null);
    }

    /// <summary>A local name answered with an IPv4 address (decision order step 9).</summary>
    public static Decision Local(IPAddress address)
    {
        if (address.AddressFamily != AddressFamily.InterNetwork)
            throw new ArgumentException("A local name's address is IPv4.", nameof(address));

        return new Decision(DecisionKind.Local, false, null, null, null, null, address);
    }

    /// <summary>A local name answered with an alias, a CNAME to target (decision order step 9).</summary>
    public static Decision Local(string target)
    {
        ArgumentException.ThrowIfNullOrEmpty(target);

        return new Decision(DecisionKind.Local, false, null, null, null, target, null);
    }
}
