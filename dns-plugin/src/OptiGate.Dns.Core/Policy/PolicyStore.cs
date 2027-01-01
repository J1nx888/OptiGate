namespace OptiGate.Dns.Core;

/// <summary>
/// Watches policy.json and swaps in a fully built engine when its content changes, so no query sees a
/// half-loaded policy. A missing or refused file keeps the engine in force and says why in PolicyError.
/// The hashed set files policies name are opened through one SetCache, so an unchanged set is mapped
/// once, and a set only the replaced engine uses is unmapped ReleaseDelay after the swap (or at the next swap).
/// A filter list's rules file is read when a policy names a version of it the policy in force didn't.
/// </summary>
public sealed class PolicyStore : IDisposable
{
    public const string FileName = "policy.json";
    public static readonly TimeSpan PollInterval = TimeSpan.FromSeconds(1);

    /// <summary>How long a replaced engine keeps the sets only it uses: long enough for every query that started on it
    /// to finish, short enough that a set a quiet household stopped using doesn't stay mapped until two more swaps.</summary>
    public static readonly TimeSpan ReleaseDelay = TimeSpan.FromSeconds(10);

    readonly string _path;
    readonly string _setsDirectory;
    readonly SetCache _sets;
    // Rules files by set name and version: the policy in force's, plus any read for a policy that couldn't load yet, so
    // neither an unchanged list nor a refused policy retried every poll is read and its regexes built again.
    Dictionary<SetReference, FilterListRulesFile> _rulesFiles = [];
    readonly TimeProvider _clock;
    readonly IPluginLog _log;
    PolicyEngine _current = PolicyEngine.NoPolicy;
    // The engine the last swap replaced and when, until its sets are released.
    PolicyEngine? _replaced;
    DateTimeOffset _replacedAt;
    string? _error;
    DateTime _seenWriteTime;
    long _seenLength = -1;
    int _polling;
    ITimer? _timer;

    public PolicyStore(string directory, TimeProvider clock, IPluginLog log)
    {
        _path = Path.Combine(directory, FileName);
        _setsDirectory = Path.Combine(directory, SetCache.DirectoryName);
        _sets = new SetCache(_setsDirectory);
        _clock = clock;
        _log = log;
    }

    public PolicyEngine Current => Volatile.Read(ref _current);

    public string? PolicyError => Volatile.Read(ref _error);

    public void Start()
    {
        Poll();
        _timer = _clock.CreateTimer(_ => Poll(), null, PollInterval, PollInterval);
    }

    /// <summary>One check of policy.json; skipped while the previous one still runs. Never throws.</summary>
    public void Poll()
    {
        if (Interlocked.Exchange(ref _polling, 1) == 1)
            return;

        try
        {
            ReloadIfChanged();
            ReleaseReplacedSets();
        }
        catch (Exception error)
        {
            Fail($"policy.json couldn't be read: {error.Message}");
        }
        finally
        {
            Volatile.Write(ref _polling, 0);
        }
    }

    public void Dispose()
    {
        _timer?.Dispose();
        _sets.Dispose();
    }

    void ReloadIfChanged()
    {
        FileInfo file = new(_path);

        if (!file.Exists)
        {
            // Forget what was seen, so a file that comes back unchanged (a restore that keeps its timestamp) is read
            // again and clears this error.
            _seenWriteTime = default;
            _seenLength = -1;
            Fail("policy.json not found");
            return;
        }

        if (file.LastWriteTimeUtc == _seenWriteTime && file.Length == _seenLength)
            return;

        string json = File.ReadAllText(_path);
        _seenWriteTime = file.LastWriteTimeUtc;
        _seenLength = file.Length;

        PolicySnapshot snapshot;

        try
        {
            snapshot = PolicySnapshot.Parse(json);
        }
        catch (PolicyFormatException error)
        {
            Fail($"policy.json refused, keeping the policy in force: {error.Message}");
            return;
        }

        if (snapshot.Version != Current.Version)
        {
            PolicyEngine next;

            try
            {
                Dictionary<SetReference, FilterListRulesFile> rulesFiles = ReadRulesFiles(snapshot.FilterLists);
                next = new PolicyEngine(
                    snapshot,
                    _sets.Open(snapshot.SetReferences),
                    rulesFiles.Values.ToDictionary(file => file.Name, StringComparer.Ordinal));
                _rulesFiles = rulesFiles;
            }
            catch (HashedSetException error)
            {
                // The controller writes a list's files before the policy naming them: read the same file again next poll.
                _seenLength = -1;
                Fail($"policy.json refused, keeping the policy in force: {error.Message}");
                return;
            }

            PolicyEngine replaced = Current;
            Volatile.Write(ref _current, next);

            // Queries still running on the replaced engine keep its sets mapped for ReleaseDelay, or until the next swap.
            _sets.Release([.. next.Sets, .. replaced.Sets]);
            _replaced = replaced;
            _replacedAt = _clock.GetUtcNow();
            _log.Write(
                $"policy {snapshot.Version} loaded: {snapshot.Rules.Count} rules, {snapshot.Categories.Count} categories, "
                + $"{snapshot.FilterLists.Count} filter lists, {next.SkippedRegex.Count} rules skipped");
        }

        Volatile.Write(ref _error, null);
    }

    // Unmaps the sets only the replaced engine used, once ReleaseDelay has passed since the swap.
    void ReleaseReplacedSets()
    {
        if (_replaced is null || _clock.GetUtcNow() - _replacedAt < ReleaseDelay)
            return;

        _replaced = null;
        _sets.Release(Current.Sets);
    }

    Dictionary<SetReference, FilterListRulesFile> ReadRulesFiles(IReadOnlyList<FilterList> lists)
    {
        Dictionary<SetReference, FilterListRulesFile> files = [];

        foreach (FilterList list in lists)
        {
            if (!_rulesFiles.TryGetValue(list.SetReference, out FilterListRulesFile? file))
            {
                file = FilterListRulesFile.Read(_setsDirectory, list);
                _rulesFiles[list.SetReference] = file;
            }

            files[list.SetReference] = file;
        }

        return files;
    }

    // Logs only when the reason changes, so a missing file isn't one line a second.
    void Fail(string message)
    {
        if (PolicyError == message)
            return;

        Volatile.Write(ref _error, message);
        _log.Write(message);
    }
}
