using System.Buffers;
using System.Text;
using System.Text.Json;

namespace OptiGate.Dns.Core.Tests;

public sealed class PluginCountersTests
{
    [Fact]
    public void Each_answer_counts_into_its_own_counter()
    {
        PluginCounters counters = new();
        counters.CountQuery(false);
        counters.CountQuery(true);

        foreach (DecisionKind kind in new[] { DecisionKind.Block, DecisionKind.NoData, DecisionKind.NxDomain, DecisionKind.ServFail, DecisionKind.Local, DecisionKind.SafeSearch, DecisionKind.Allow, DecisionKind.Refused, DecisionKind.Rewrite })
            counters.CountAnswer(kind);

        counters.CountAaaaFiltered();
        counters.CountRebindingBlocked();
        counters.CountBackupAnswered();
        counters.CountBackupFailed();

        ArrayBufferWriter<byte> buffer = new();

        using (Utf8JsonWriter json = new(buffer))
        {
            json.WriteStartObject();
            counters.WriteTo(json);
            json.WriteEndObject();
        }

        Assert.Equal(
            """{"counters":{"queries":2,"blocked":1,"nodata":1,"nxdomain":1,"servfail":1,"refused":1,"local":1,"rewritten":2,"bypassed":1,"aaaa_filtered":1,"rebinding_blocked":1,"backup_answered":1,"backup_failed":1}}""",
            Encoding.UTF8.GetString(buffer.WrittenSpan));
    }
}
