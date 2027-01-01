namespace OptiGate.Dns.Core;

/// <summary>
/// The hashed set files the loaded policies use, opened once per name and version and shared between engines. Open
/// refuses a missing file or one whose header version isn't the policy's; Release unmaps every file the engines kept
/// in force no longer use.
/// </summary>
public sealed class SetCache : IDisposable
{
    public const string DirectoryName = "sets";

    readonly string _directory;
    readonly Dictionary<SetReference, HashedSetFile> _open = [];
    readonly Lock _lock = new();
    bool _disposed;

    public SetCache(string directory)
    {
        _directory = directory;
    }

    /// <summary>
    /// The files `references` name, keyed by name; throws HashedSetException when one can't be used. All or nothing:
    /// a refused policy leaves no newly opened file mapped, however many polls refuse it.
    /// </summary>
    public IReadOnlyDictionary<string, HashedSetFile> Open(IReadOnlyList<SetReference> references)
    {
        lock (_lock)
        {
            ObjectDisposedException.ThrowIf(_disposed, this);
            Dictionary<string, HashedSetFile> sets = new(StringComparer.Ordinal);
            Dictionary<SetReference, HashedSetFile> opened = [];

            try
            {
                foreach (SetReference reference in references)
                {
                    if (!_open.TryGetValue(reference, out HashedSetFile? set) && !opened.TryGetValue(reference, out set))
                    {
                        set = OpenChecked(reference);
                        opened.Add(reference, set);
                    }

                    sets[reference.Name] = set;
                }
            }
            catch
            {
                foreach (HashedSetFile set in opened.Values)
                    set.Dispose();

                throw;
            }

            foreach ((SetReference reference, HashedSetFile set) in opened)
                _open.Add(reference, set);

            return sets;
        }
    }

    /// <summary>How many files are mapped (tests).</summary>
    internal int OpenCount
    {
        get
        {
            lock (_lock)
                return _open.Count;
        }
    }

    /// <summary>Unmaps every open file that isn't in `keep`.</summary>
    public void Release(IEnumerable<HashedSetFile> keep)
    {
        lock (_lock)
        {
            HashSet<HashedSetFile> kept = [.. keep];

            foreach ((SetReference reference, HashedSetFile set) in _open.ToList())
            {
                if (kept.Contains(set))
                    continue;

                _open.Remove(reference);
                set.Dispose();
            }
        }
    }

    public void Dispose()
    {
        lock (_lock)
        {
            _disposed = true;

            foreach (HashedSetFile set in _open.Values)
                set.Dispose();

            _open.Clear();
        }
    }

    HashedSetFile OpenChecked(SetReference reference)
    {
        HashedSetFile set = HashedSetFile.Open(Path.Combine(_directory, reference.Name + HashedSetFile.Extension));

        if (set.Version != reference.Version)
        {
            long found = set.Version;
            set.Dispose();

            throw new HashedSetException($"{reference.Name}{HashedSetFile.Extension} has version {found}; the policy names {reference.Version}");
        }

        return set;
    }
}
