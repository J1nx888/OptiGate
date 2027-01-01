using System.Text.Json.Nodes;

namespace OptiGate.Dns.Core.Tests;

/// <summary>One decisions.json line, {"client","name","qtype","kind",...}, as tests/dns_contract/build_fixture.py writes it.</summary>
internal static class ContractLine
{
    public static JsonObject Of(string client, string name, string qtype, Decision decision)
    {
        JsonObject line = new()
        {
            ["client"] = client,
            ["name"] = name,
            ["qtype"] = qtype,
            ["kind"] = KindName(decision.Kind),
        };

        if (decision.Kind == DecisionKind.Block)
        {
            line["block_page"] = decision.BlockPage;
            line["reason"] = decision.Reason;

            if (decision.CategoryId is long category)
                line["category"] = category;

            if (decision.ListId is long list)
                line["list"] = list;
        }

        // A filter list's other answers carry its reason and list, and a category's answer its reason and category, as a block
        // does; a rule's NXDOMAIN or empty answer doesn't.
        if (decision.Kind is DecisionKind.NxDomain or DecisionKind.NoData or DecisionKind.Refused or DecisionKind.ServFail && decision.Reason is not null)
        {
            line["reason"] = decision.Reason;

            if (decision.CategoryId is long category)
                line["category"] = category;
            else
                line["list"] = decision.ListId;
        }

        if (decision.Kind == DecisionKind.Rewrite)
        {
            line["reason"] = decision.Reason;
            line["list"] = decision.ListId;

            if (decision.Target is not null)
                line["cname"] = decision.Target;
            else
                line["records"] = new JsonArray([.. decision.Records.Select(record => (JsonNode)record.ToString())]);
        }

        if (decision.Kind is DecisionKind.Local or DecisionKind.SafeSearch)
        {
            if (decision.Address is not null)
                line["a"] = decision.Address.ToString();

            if (decision.Target is not null)
                line["cname"] = decision.Target;
        }

        return line;
    }

    /// <summary>Sorted keys, so two lines compare as text whatever order they were written in.</summary>
    public static string Canonical(JsonObject line)
    {
        return new JsonObject(line
            .OrderBy(property => property.Key, StringComparer.Ordinal)
            .Select(property => KeyValuePair.Create(property.Key, property.Value?.DeepClone())))
            .ToJsonString();
    }

    public static QueryType QueryTypeOf(string qtype)
    {
        return qtype switch
        {
            "A" => QueryType.A,
            "AAAA" => QueryType.AAAA,
            "HTTPS" => QueryType.HTTPS,
            "TXT" => QueryType.TXT,
            "MX" => QueryType.MX,
            _ => QueryType.Other,
        };
    }

    static string KindName(DecisionKind kind)
    {
        return kind switch
        {
            DecisionKind.Allow => "allow",
            DecisionKind.AllowBypass => "bypass",
            DecisionKind.Block => "block",
            DecisionKind.NoData => "nodata",
            DecisionKind.NxDomain => "nxdomain",
            DecisionKind.ServFail => "servfail",
            DecisionKind.Local => "local",
            DecisionKind.SafeSearch => "safesearch",
            DecisionKind.Refused => "refused",
            DecisionKind.Rewrite => "rewrite",
            _ => throw new ArgumentOutOfRangeException(nameof(kind)),
        };
    }
}
