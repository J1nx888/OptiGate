using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>The matches that apply to one client for one name (decision order step 5), in policy order.</summary>
internal sealed class QueryMatches
{
    readonly List<BlockMatch> _hard = [];
    readonly List<BlockMatch> _soft = [];

    public bool NxDomain { get; private set; }

    public bool Strip { get; private set; }

    public bool Bypass { get; private set; }

    public bool HasHard => _hard.Count > 0;

    public bool HasSoft => _soft.Count > 0;

    public void AddNxDomain() => NxDomain = true;

    public void AddHard(BlockMatch match) => _hard.Add(match);

    public void AddSoft(BlockMatch match) => _soft.Add(match);

    public void AddStrip() => Strip = true;

    public void AddBypass() => Bypass = true;

    /// <summary>
    /// Step 6: the block page needs an address (the first match's own, or the policy's) and any hard match asking
    /// for it; the reason is the first match's; the category is named only when every hard match is a category. When every hard match is a
    /// category with the same answer other than Block, that answer replaces the block; a mix keeps the block.
    /// </summary>
    public Decision HardBlock(IPAddress? blockPageAddress)
    {
        BlockMatch first = _hard[0];
        bool onlyCategories = _hard.TrueForAll(match => match.CategoryId is not null);

        if (onlyCategories && first.Answer != DecisionKind.Block && _hard.TrueForAll(match => match.Answer == first.Answer))
            return Decision.CategoryAnswer(first.Answer, first.CategoryId!.Value);

        bool showPage = _hard.Exists(match => match.BlockPage);

        return Decision.Block(showPage ? first.Address ?? blockPageAddress : null, first.Reason, onlyCategories ? first.CategoryId : null, null);
    }

    /// <summary>Step 7: never the block page; the first match's answer when it isn't Block.</summary>
    public Decision SoftBlock()
    {
        BlockMatch first = _soft[0];

        if (first.Answer != DecisionKind.Block)
            return Decision.CategoryAnswer(first.Answer, first.CategoryId!.Value);

        return Decision.Block(null, first.Reason, first.CategoryId, null);
    }
}
