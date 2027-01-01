using System.Globalization;

namespace OptiGate.Dns.Core;

/// <summary>The timestamp format of common/db.py's now_iso(): 2026-10-07T12:00:00Z.</summary>
internal static class IsoTime
{
    public static string Format(DateTimeOffset value)
    {
        return value.UtcDateTime.ToString("yyyy'-'MM'-'dd'T'HH':'mm':'ss'Z'", CultureInfo.InvariantCulture);
    }
}
