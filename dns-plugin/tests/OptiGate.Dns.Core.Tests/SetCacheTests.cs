namespace OptiGate.Dns.Core.Tests;

public sealed class SetCacheTests : IDisposable
{
    readonly string _directory = Directory.CreateTempSubdirectory("optigate-dns-").FullName;

    public void Dispose() => Directory.Delete(_directory, recursive: true);

    [Fact]
    public void An_unchanged_name_and_version_is_mapped_once()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        using SetCache cache = new(_directory);

        HashedSetFile first = cache.Open([new SetReference("category-3", 7)])["category-3"];
        HashedSetFile second = cache.Open([new SetReference("category-3", 7)])["category-3"];

        Assert.Same(first, second);
    }

    [Fact]
    public void A_set_with_another_header_version_or_no_file_is_refused()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        using SetCache cache = new(_directory);

        HashedSetException other = Assert.Throws<HashedSetException>(() => cache.Open([new SetReference("category-3", 8)]));
        HashedSetException missing = Assert.Throws<HashedSetException>(() => cache.Open([new SetReference("category-4", 1)]));

        Assert.Contains("has version 7; the policy names 8", other.Message);
        Assert.Contains("category-4.hset not found", missing.Message);
    }

    [Fact]
    public void Release_unmaps_only_the_sets_nobody_keeps()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        TestSets.WriteNames(_directory, "category-4", 1, "roblox.com");
        using SetCache cache = new(_directory);
        IReadOnlyDictionary<string, HashedSetFile> sets = cache.Open([new SetReference("category-3", 7), new SetReference("category-4", 1)]);

        cache.Release([sets["category-3"]]);

        Assert.True(sets["category-3"].Contains(NameHash.Hash56("tiktok.com")));
        Assert.Throws<ObjectDisposedException>(() => sets["category-4"].Contains(NameHash.Hash56("roblox.com")));
    }

    [Fact]
    public void A_refused_open_leaves_nothing_newly_mapped()
    {
        TestSets.WriteNames(_directory, "category-3", 7, "tiktok.com");
        using SetCache cache = new(_directory);

        for (int poll = 0; poll < 3; poll++)
            Assert.Throws<HashedSetException>(() => cache.Open([new SetReference("category-3", 7), new SetReference("category-4", 1)]));

        Assert.Equal(0, cache.OpenCount);
        Assert.True(cache.Open([new SetReference("category-3", 7)])["category-3"].Contains(NameHash.Hash56("tiktok.com")));
        Assert.Equal(1, cache.OpenCount);
    }
}
