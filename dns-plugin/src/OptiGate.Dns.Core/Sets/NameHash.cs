using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;

namespace OptiGate.Dns.Core;

/// <summary>The name half of a hashed set entry, exactly as common/hashed_set.py computes it.</summary>
public static class NameHash
{
    /// <summary>The first seven bytes of SHA-256 over the name's UTF-8, big-endian: an entry's top 56 bits.</summary>
    public static ulong Hash56(string name)
    {
        Span<byte> digest = stackalloc byte[SHA256.HashSizeInBytes];
        SHA256.HashData(Encoding.UTF8.GetBytes(name), digest);

        return BinaryPrimitives.ReadUInt64BigEndian(digest) >> 8;
    }
}
