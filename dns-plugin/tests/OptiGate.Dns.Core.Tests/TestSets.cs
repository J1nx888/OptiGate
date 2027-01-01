using System.Buffers.Binary;

namespace OptiGate.Dns.Core.Tests;

/// <summary>Writes hashed set files the way common/hashed_set.py does, for tests.</summary>
internal static class TestSets
{
    public static ulong Entry(string name, byte flags = 0) => (NameHash.Hash56(name) << 8) | flags;

    /// <summary>Writes directory/name.hset: the header, then the entries sorted with duplicates removed.</summary>
    public static string Write(string directory, string name, long version, params ulong[] entries)
    {
        ulong[] sorted = [.. entries.Distinct().Order()];
        byte[] bytes = new byte[HashedSetFile.HeaderSize + sorted.Length * HashedSetFile.EntrySize];

        "OGHSET01"u8.CopyTo(bytes);
        BinaryPrimitives.WriteInt64LittleEndian(bytes.AsSpan(8), version);
        BinaryPrimitives.WriteInt64LittleEndian(bytes.AsSpan(16), sorted.Length);

        for (int index = 0; index < sorted.Length; index++)
            BinaryPrimitives.WriteUInt64LittleEndian(bytes.AsSpan(HashedSetFile.HeaderSize + index * HashedSetFile.EntrySize), sorted[index]);

        string path = Path.Combine(directory, name + HashedSetFile.Extension);
        File.WriteAllBytes(path, bytes);

        return path;
    }

    public static string WriteNames(string directory, string name, long version, params string[] names) =>
        Write(directory, name, version, [.. names.Select(item => Entry(item))]);
}
