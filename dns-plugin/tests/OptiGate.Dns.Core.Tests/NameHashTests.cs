namespace OptiGate.Dns.Core.Tests;

/// <summary>NameHash must give exactly what common/hashed_set.py gives.</summary>
public sealed class NameHashTests
{
    [Theory]
    [InlineData("tiktok.com", 0x154CF1B733D078UL)]
    [InlineData("app-measurement.com", 0x5278E3F7E95D80UL)]
    [InlineData("bigsite.example", 0x003F8DDA945156UL)]
    public void A_name_hashes_to_the_first_seven_bytes_of_its_sha256(string name, ulong hash56)
    {
        Assert.Equal(hash56, NameHash.Hash56(name));
    }
}
