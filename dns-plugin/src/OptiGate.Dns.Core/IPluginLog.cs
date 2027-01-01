namespace OptiGate.Dns.Core;

/// <summary>Where the plugin's background workers report problems: Technitium's log, through the App.</summary>
public interface IPluginLog
{
    void Write(string message);

    void Write(string message, Exception error);
}
