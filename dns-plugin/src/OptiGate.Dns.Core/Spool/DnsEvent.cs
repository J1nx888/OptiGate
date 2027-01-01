using System.Buffers;
using System.Text;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>
/// One line of an events file (docs/backend/dns-plugin.md, "Files on /config/dns"): a block with its Report reason,
/// or a resolved lookup.
/// </summary>
public sealed class DnsEvent
{
    public const string BlockKind = "block";
    public const string ResolvedKind = "resolved";
    public const string RewriteKind = "rewrite";

    DnsEvent(DateTimeOffset timestamp, string client, string name, string queryTypeName, string kind, string? reason, long? categoryId, long? listId)
    {
        Timestamp = timestamp;
        Client = client;
        Name = name;
        QueryTypeName = queryTypeName;
        Kind = kind;
        Reason = reason;
        CategoryId = categoryId;
        ListId = listId;
    }

    public DateTimeOffset Timestamp { get; }

    public string Client { get; }

    /// <summary>Lower case, no trailing dot.</summary>
    public string Name { get; }

    /// <summary>"A", "AAAA", "HTTPS", ... (Technitium's record-type name).</summary>
    public string QueryTypeName { get; }

    public string Kind { get; }

    public string? Reason { get; }

    public long? CategoryId { get; }

    public long? ListId { get; }

    public static DnsEvent Block(DateTimeOffset timestamp, string client, string name, string queryTypeName, string reason, long? categoryId, long? listId)
    {
        return new DnsEvent(timestamp, client, name, queryTypeName, BlockKind, reason, categoryId, listId);
    }

    /// <summary>A filter list's custom answer: an allowed row on the Report, named after the list.</summary>
    public static DnsEvent Rewrite(DateTimeOffset timestamp, string client, string name, string queryTypeName, string reason, long listId)
    {
        return new DnsEvent(timestamp, client, name, queryTypeName, RewriteKind, reason, null, listId);
    }

    public static DnsEvent Resolved(DateTimeOffset timestamp, string client, string name, string queryTypeName)
    {
        return new DnsEvent(timestamp, client, name, queryTypeName, ResolvedKind, null, null, null);
    }

    public string ToJsonLine()
    {
        ArrayBufferWriter<byte> buffer = new();

        using (Utf8JsonWriter json = new(buffer))
        {
            json.WriteStartObject();
            json.WriteString("ts", IsoTime.Format(Timestamp));
            json.WriteString("client", Client);
            json.WriteString("name", Name);
            json.WriteString("qtype", QueryTypeName);
            json.WriteString("kind", Kind);

            if (Reason is not null)
                json.WriteString("reason", Reason);

            if (CategoryId is long category)
                json.WriteNumber("category", category);

            if (ListId is long list)
                json.WriteNumber("list", list);

            json.WriteEndObject();
        }

        return Encoding.UTF8.GetString(buffer.WrittenSpan);
    }
}
