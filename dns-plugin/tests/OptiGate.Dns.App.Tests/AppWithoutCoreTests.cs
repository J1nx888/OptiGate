using System.Reflection;
using System.Runtime.Loader;
using DnsServerCore.ApplicationCommon;
using TechnitiumLibrary.Net.Dns;
using TechnitiumLibrary.Net.Dns.ResourceRecords;

namespace OptiGate.Dns.App.Tests;

/// <summary>
/// The App with OptiGate.Dns.Core unloadable, as in technitium VM step 7 (a release whose OptiGate.Dns.Core.dll is
/// missing): what .NET throws while compiling a hook's work must not reach Technitium, which would answer unfiltered.
/// Nor may an answer task that faults later.
/// </summary>
public sealed class AppWithoutCoreTests
{
    // Loads its own copy of the App; Technitium's assemblies come from the default context, so the interfaces match.
    sealed class WithoutCore() : AssemblyLoadContext("optigate-without-core", isCollectible: true)
    {
        protected override Assembly? Load(AssemblyName name) =>
            name.Name == "OptiGate.Dns.Core" ? throw new FileNotFoundException("OptiGate.Dns.Core is missing in this test") : null;
    }

    [Fact]
    public async Task Every_hook_fails_closed_when_its_code_cant_load()
    {
        WithoutCore context = new();

        try
        {
            Type type = context.LoadFromAssemblyPath(typeof(App).Assembly.Location).GetType(typeof(App).FullName!)!;
            object app = Activator.CreateInstance(type)!;
            FakeDnsServer server = new();
            DnsDatagram request = Queries.For("doubleclick.net", DnsResourceRecordType.A);
            DnsDatagram resolved = Queries.Resolved(request, "142.250.65.98");

            await Assert.ThrowsAnyAsync<Exception>(() => ((IDnsApplication)app).InitializeAsync(server, null));

            Assert.False(await ((IDnsRequestBlockingHandler)app).IsAllowedAsync(request, Queries.Kid));
            Assert.Equal(DnsResponseCode.ServerFailure, (await ((IDnsRequestBlockingHandler)app).ProcessRequestAsync(request, Queries.Kid))!.RCODE);
            Assert.Null(await ((IDnsAuthoritativeRequestHandler)app).ProcessRequestAsync(
                Queries.For(App.ProbeName, DnsResourceRecordType.TXT), Queries.Box, DnsTransportProtocol.Udp, true));
            Assert.Equal(DnsResponseCode.ServerFailure,
                (await ((IDnsPostProcessor)app).PostProcessAsync(request, Queries.Kid, DnsTransportProtocol.Udp, resolved))!.RCODE);
            await ((IDnsQueryLogger)app).InsertLogAsync(DateTime.UtcNow, request, Queries.Kid, DnsTransportProtocol.Udp, resolved);

            ((IDisposable)app).Dispose();

            Assert.Single(server.Log, line => line.Contains("can't run its code"));
        }
        finally
        {
            context.Unload();
        }
    }

    [Fact]
    public async Task An_answer_task_that_faults_later_is_servfail()
    {
        using App app = new();
        DnsDatagram request = Queries.For("doubleclick.net", DnsResourceRecordType.A);
        DnsDatagram resolved = Queries.Resolved(request, "142.250.65.98");
        TaskCompletionSource<DnsDatagram?> later = new();

        Task<DnsDatagram?> answer = app.ClosedOnFault(later.Task, request);
        later.SetException(new MissingMethodException("a type changed under the plugin"));

        Assert.Equal(DnsResponseCode.ServerFailure, (await answer)!.RCODE);
        Assert.Same(resolved, await app.ClosedOnFault(Task.FromResult<DnsDatagram?>(resolved), request));
    }
}
