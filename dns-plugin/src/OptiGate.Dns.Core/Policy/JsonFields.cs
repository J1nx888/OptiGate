using System.Net;
using System.Net.Sockets;
using System.Text.Json;

namespace OptiGate.Dns.Core;

/// <summary>One JSON object of policy.json, read with strict types. Every problem names the field.</summary>
internal sealed class JsonFields
{
    readonly JsonElement _element;

    public JsonFields(JsonElement element, string location)
    {
        if (element.ValueKind != JsonValueKind.Object)
            throw new PolicyFormatException($"{location} must be a JSON object");

        _element = element;
        Location = location;
    }

    public string Location { get; }

    public IReadOnlyList<string> Keys => _element.EnumerateObject().Select(property => property.Name).ToList();

    public bool Has(string key)
    {
        return _element.TryGetProperty(key, out _);
    }

    public JsonElement Required(string key)
    {
        if (!_element.TryGetProperty(key, out JsonElement value))
            throw new PolicyFormatException($"{Location} has no \"{key}\"");

        return value;
    }

    public void Absent(string key, string reason)
    {
        if (_element.TryGetProperty(key, out _))
            throw new PolicyFormatException($"{Location}.{key} {reason}");
    }

    public int Integer(string key)
    {
        JsonElement value = Required(key);

        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt32(out int number))
            throw Wrong(key, "an integer");

        return number;
    }

    public long Long(string key)
    {
        JsonElement value = Required(key);

        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out long number))
            throw Wrong(key, "an integer");

        return number;
    }

    public bool Boolean(string key)
    {
        return Required(key).ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            _ => throw Wrong(key, "true or false"),
        };
    }

    public string Text(string key)
    {
        return NullableText(key) ?? throw Wrong(key, "a non-empty string");
    }

    public string? NullableText(string key)
    {
        JsonElement value = Required(key);

        if (value.ValueKind == JsonValueKind.Null)
            return null;

        string? text = value.ValueKind == JsonValueKind.String ? value.GetString() : null;

        if (string.IsNullOrEmpty(text))
            throw Wrong(key, "a non-empty string or null");

        return text;
    }

    public IReadOnlyList<JsonElement> Array(string key)
    {
        return NullableArray(key) ?? throw Wrong(key, "an array");
    }

    public IReadOnlyList<JsonElement>? NullableArray(string key)
    {
        JsonElement value = Required(key);

        return value.ValueKind switch
        {
            JsonValueKind.Array => value.EnumerateArray().ToList(),
            JsonValueKind.Null => null,
            _ => throw Wrong(key, "an array"),
        };
    }

    public JsonFields Object(string key)
    {
        return new JsonFields(Required(key), $"{Location}.{key}");
    }

    public IPAddress? NullableIPv4(string key)
    {
        string? text = NullableText(key);

        return text is null ? null : IPv4(text, $"{Location}.{key}");
    }

    public IReadOnlySet<IPAddress> IPv4Set(string key)
    {
        return NullableIPv4Set(key) ?? throw Wrong(key, "an array");
    }

    public IReadOnlySet<IPAddress>? NullableIPv4Set(string key)
    {
        IReadOnlyList<JsonElement>? items = NullableArray(key);

        return items is null ? null : Addresses(items, $"{Location}.{key}");
    }

    static HashSet<IPAddress> Addresses(IReadOnlyList<JsonElement> items, string location)
    {
        HashSet<IPAddress> addresses = [];

        foreach (JsonElement item in items)
        {
            string text = item.ValueKind == JsonValueKind.String ? item.GetString() ?? "" : item.ToString();
            addresses.Add(IPv4(text, location));
        }

        return addresses;
    }

    // Canonical dotted quads only: "192.168.1" and "::ffff:192.168.1.10" parse as addresses but aren't what the controller writes.
    static IPAddress IPv4(string text, string location)
    {
        if (IPAddress.TryParse(text, out IPAddress? address) && address.AddressFamily == AddressFamily.InterNetwork && address.ToString() == text)
            return address;

        throw new PolicyFormatException($"{location} \"{text}\" isn't an IPv4 address");
    }

    PolicyFormatException Wrong(string key, string expected)
    {
        return new PolicyFormatException($"{Location}.{key} must be {expected}");
    }
}
