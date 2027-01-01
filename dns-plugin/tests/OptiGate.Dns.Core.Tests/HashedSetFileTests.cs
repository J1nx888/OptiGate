using System.Buffers.Binary;

namespace OptiGate.Dns.Core.Tests;

public sealed class HashedSetFileTests : IDisposable
{
    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;

    public void Dispose() => Directory.Delete(_directory, recursive: true);

    [Fact]
    public void A_set_reads_its_header_and_finds_each_listed_name_and_no_other()
    {
        string path = TestSets.WriteNames(_directory, "category-3", 5000000001, "tiktok.com", "app-measurement.com");

        using HashedSetFile set = HashedSetFile.Open(path);

        Assert.Equal(("category-3", 5000000001L, 2L), (set.Name, set.Version, set.Count));
        Assert.True(set.Contains(NameHash.Hash56("tiktok.com")));
        Assert.True(set.Contains(NameHash.Hash56("app-measurement.com")));
        Assert.False(set.Contains(NameHash.Hash56("www.tiktok.com")));
    }

    [Fact]
    public void Every_name_of_a_large_set_is_found_and_a_lookalike_is_not()
    {
        string[] names = [.. Enumerable.Range(0, 10_000).Select(number => $"bulk{number:D5}.test")];

        using HashedSetFile set = HashedSetFile.Open(TestSets.WriteNames(_directory, "category-5", 3, names));

        Assert.All(names, name => Assert.True(set.Contains(NameHash.Hash56(name)), name));
        Assert.False(set.Contains(NameHash.Hash56("bulk10000.test")));
    }

    [Fact]
    public void CollectFlags_returns_the_flags_of_every_entry_for_one_name()
    {
        string path = TestSets.Write(_directory, "filterlist-2", 9, TestSets.Entry("ads.example", 0x01), TestSets.Entry("ads.example", 0x02), TestSets.Entry("tracker.example"));
        using HashedSetFile set = HashedSetFile.Open(path);
        List<byte> flags = [];

        set.CollectFlags(NameHash.Hash56("ads.example"), flags);

        Assert.Equal(new byte[] { 0x01, 0x02 }, flags);
    }

    [Fact]
    public void An_empty_set_finds_nothing()
    {
        using HashedSetFile set = HashedSetFile.Open(TestSets.Write(_directory, "category-4", 1));

        Assert.Equal(0L, set.Count);
        Assert.False(set.Contains(NameHash.Hash56("tiktok.com")));
    }

    [Fact]
    public void A_missing_short_foreign_mis_sized_or_unsorted_file_is_refused()
    {
        byte[] good = File.ReadAllBytes(TestSets.Write(_directory, "good", 7, 1UL << 8, 2UL << 8));
        byte[] unsorted = (byte[])good.Clone();
        BinaryPrimitives.WriteUInt64LittleEndian(unsorted.AsSpan(HashedSetFile.HeaderSize), 3UL << 8);

        Dictionary<string, byte[]?> files = new()
        {
            ["missing"] = null,
            ["short"] = good[..16],
            ["foreign"] = [.. "NOTASET!"u8.ToArray(), .. good[8..]],
            ["missized"] = good[..^1],
            ["unsorted"] = unsorted,
        };

        foreach ((string name, byte[]? bytes) in files)
        {
            string path = Path.Combine(_directory, name + HashedSetFile.Extension);

            if (bytes is not null)
                File.WriteAllBytes(path, bytes);

            HashedSetException error = Assert.Throws<HashedSetException>(() => HashedSetFile.Open(path));
            Assert.Contains(name + HashedSetFile.Extension, error.Message);
        }
    }

    [Fact]
    public void A_header_version_above_the_largest_signed_64_bit_value_is_refused()
    {
        byte[] bytes = File.ReadAllBytes(TestSets.Write(_directory, "category-3", 7, 1UL << 8));
        BinaryPrimitives.WriteUInt64LittleEndian(bytes.AsSpan(8), 1UL << 63);
        string path = Path.Combine(_directory, "category-3" + HashedSetFile.Extension);
        File.WriteAllBytes(path, bytes);

        HashedSetException error = Assert.Throws<HashedSetException>(() => HashedSetFile.Open(path));
        Assert.Contains("version above 2^63 - 1", error.Message);
    }
}
