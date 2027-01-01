using System.Net;

namespace OptiGate.Dns.Core;

/// <summary>
/// A .rules line's ipaddress value: one answer address, "lan" (the private ranges rebinding protection keeps public
/// names out of, AnswerAddress.IsPrivate) or "loopback" (127.0.0.0/8 and ::1).
/// </summary>
internal sealed class AddressCondition
{
    const string Lan = "lan";
    const string Loopback = "loopback";

    readonly string _keyword;
    readonly IPAddress? _address;

    AddressCondition(string keyword, IPAddress? address)
    {
        _keyword = keyword;
        _address = address;
    }

    public bool Fits(IPAddress answer)
    {
        AnswerAddress unmapped = new(answer);

        return _keyword switch
        {
            Lan => unmapped.IsPrivate,
            Loopback => IPAddress.IsLoopback(unmapped.Address),
            _ => unmapped.Address.Equals(_address),
        };
    }

    /// <summary>The condition, or null for a value not written the canonical way.</summary>
    public static AddressCondition? Parse(string value)
    {
        if (value is Lan or Loopback)
            return new AddressCondition(value, null);

        return WrittenAddress.Parse(value) is IPAddress address ? new AddressCondition("", address) : null;
    }
}
