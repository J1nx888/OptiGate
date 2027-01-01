namespace OptiGate.Dns.Core.Tests;

/// <summary>Keeps every line the code under test logs.</summary>
internal sealed class RecordingLog : IPluginLog
{
    public List<string> Lines { get; } = [];

    public void Write(string message) => Lines.Add(message);

    public void Write(string message, Exception error) => Lines.Add(message);
}
