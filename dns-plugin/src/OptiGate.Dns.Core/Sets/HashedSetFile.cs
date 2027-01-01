using System.Buffers.Binary;
using System.Collections.Concurrent;
using System.IO.MemoryMappedFiles;

namespace OptiGate.Dns.Core;

/// <summary>
/// One hashed set file (.hset; docs/backend/dns-plugin.md, "Category sets"), memory-mapped read-only: a 32-byte
/// little-endian header (magic, version, entry count, reserved), then sorted 64-bit entries whose top 56 bits are a
/// name's Hash56 and whose low 8 bits are flags. Lookups binary-search the mapping; nothing is copied into managed
/// memory.
/// </summary>
public sealed class HashedSetFile : IDisposable
{
    public const string Extension = ".hset";
    public const int HeaderSize = 32;
    public const int EntrySize = 8;
    const int FlagBits = 8;

    static readonly ulong Magic = BinaryPrimitives.ReadUInt64LittleEndian("OGHSET01"u8);

    readonly MemoryMappedFile _file;
    readonly MemoryMappedViewAccessor _view;

    // EntriesWith's answers, read once per flag: an open set is shared by every policy that names its version.
    readonly ConcurrentDictionary<byte, IReadOnlyList<ulong>> _flagged = new();

    HashedSetFile(string name, MemoryMappedFile file, MemoryMappedViewAccessor view, long version, long count)
    {
        Name = name;
        _file = file;
        _view = view;
        Version = version;
        Count = count;
    }

    /// <summary>The file name without ".hset", e.g. category-3.</summary>
    public string Name { get; }

    public long Version { get; }

    public long Count { get; }

    /// <summary>Opens and checks one set file; throws HashedSetException for a missing, short, foreign, mis-sized or unsorted one.</summary>
    public static HashedSetFile Open(string path)
    {
        string name = Path.GetFileNameWithoutExtension(path);
        FileStream stream = OpenStream(path, name);
        MemoryMappedFile? file = null;
        MemoryMappedViewAccessor? view = null;

        try
        {
            long length = stream.Length;

            if (length < HeaderSize)
                throw new HashedSetException($"{name}{Extension} is {length} bytes, shorter than the {HeaderSize}-byte header");

            file = MemoryMappedFile.CreateFromFile(stream, null, 0, MemoryMappedFileAccess.Read, HandleInheritability.None, leaveOpen: false);
            view = file.CreateViewAccessor(0, length, MemoryMappedFileAccess.Read);

            return Checked(name, file, view, length);
        }
        catch
        {
            view?.Dispose();

            if (file is null)
                stream.Dispose();
            else
                file.Dispose();

            throw;
        }
    }

    public bool Contains(ulong hash56)
    {
        long index = LowerBound(hash56);

        return index < Count && Entry(index) >> FlagBits == hash56;
    }

    /// <summary>Adds the flags of every entry whose name hash is hash56 (filter lists read exact, allow and important).</summary>
    public void CollectFlags(ulong hash56, List<byte> into)
    {
        for (long index = LowerBound(hash56); index < Count; index++)
        {
            ulong entry = Entry(index);

            if (entry >> FlagBits != hash56)
                return;

            into.Add((byte)(entry & byte.MaxValue));
        }
    }

    /// <summary>Every entry (hash and flags) that carries all of flag's bits, in file order: one pass over the file, the first time.</summary>
    public IReadOnlyList<ulong> EntriesWith(byte flag) => _flagged.GetOrAdd(flag, ScanFor);

    IReadOnlyList<ulong> ScanFor(byte flag)
    {
        List<ulong> entries = [];

        for (long index = 0; index < Count; index++)
        {
            ulong entry = Entry(index);

            if ((entry & flag) == flag)
                entries.Add(entry);
        }

        return entries;
    }

    public void Dispose()
    {
        _view.Dispose();
        _file.Dispose();
    }

    static FileStream OpenStream(string path, string name)
    {
        try
        {
            return new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new HashedSetException($"{name}{Extension} not found");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            throw new HashedSetException($"{name}{Extension} couldn't be opened: {error.Message}");
        }
    }

    static HashedSetFile Checked(string name, MemoryMappedFile file, MemoryMappedViewAccessor view, long length)
    {
        if (ReadLittleEndian(view, 0) != Magic)
            throw new HashedSetException($"{name}{Extension} isn't a hashed set file");

        ulong version = ReadLittleEndian(view, 8);
        ulong count = ReadLittleEndian(view, 16);
        long body = length - HeaderSize;

        if (version > long.MaxValue)
            throw new HashedSetException($"{name}{Extension} has a version above 2^63 - 1");

        if (body % EntrySize != 0 || count != (ulong)(body / EntrySize))
            throw new HashedSetException($"{name}{Extension} is {length} bytes; its header says {count} entries");

        HashedSetFile set = new(name, file, view, (long)version, (long)count);
        set.CheckSorted();

        return set;
    }

    void CheckSorted()
    {
        ulong previous = Count > 0 ? Entry(0) : 0;

        for (long index = 1; index < Count; index++)
        {
            ulong current = Entry(index);

            if (current <= previous)
                throw new HashedSetException($"{Name}{Extension} isn't sorted at entry {index}");

            previous = current;
        }
    }

    // The first index whose entry's name hash is at least hash56.
    long LowerBound(ulong hash56)
    {
        long low = 0;
        long high = Count;

        while (low < high)
        {
            long middle = low + (high - low) / 2;

            if (Entry(middle) >> FlagBits < hash56)
                low = middle + 1;
            else
                high = middle;
        }

        return low;
    }

    ulong Entry(long index) => ReadLittleEndian(_view, HeaderSize + index * EntrySize);

    static ulong ReadLittleEndian(MemoryMappedViewAccessor view, long position)
    {
        ulong value = view.ReadUInt64(position);

        return BitConverter.IsLittleEndian ? value : BinaryPrimitives.ReverseEndianness(value);
    }
}
