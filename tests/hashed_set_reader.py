"""Reads a hashed set file (.hset, common/hashed_set.py) back, for tests and
tests/dns_contract/build_fixture.py."""
from __future__ import annotations

import bisect
import sys
from array import array

import hashed_set


class HashedSetReader:
    """A set file read whole into memory: for tests and the contract fixture's reference decisions.
    The DNS App reads sets itself; nothing in production reads one back (internal #360)."""

    def __init__(self, path: str) -> None:
        with open(path, "rb") as f:
            data = f.read()

        if len(data) < hashed_set.HEADER_SIZE:
            raise ValueError(f"{path}: shorter than a set header")
        magic, version, count, _reserved = hashed_set._HEADER.unpack_from(data)
        if magic != hashed_set.MAGIC or len(data) != hashed_set.HEADER_SIZE + count * hashed_set._ENTRY_SIZE:
            raise ValueError(f"{path}: not a set file of {count} entries")

        entries = array("Q")
        entries.frombytes(data[hashed_set.HEADER_SIZE:])
        if sys.byteorder == "big":
            entries.byteswap()

        self._version = version
        self._entries = entries

    @property
    def version(self) -> int:
        return self._version

    def __len__(self) -> int:
        return len(self._entries)

    def flags_for(self, name: str) -> list[int]:
        """The flags of every entry for exactly this name; the caller walks the parent domains."""
        hash56 = hashed_set.SetEntry(name).hash56
        index = bisect.bisect_left(self._entries, hash56 << hashed_set._FLAG_BITS)

        flags = []
        while index < len(self._entries) and self._entries[index] >> hashed_set._FLAG_BITS == hash56:
            flags.append(self._entries[index] & hashed_set._FLAG_MASK)
            index += 1
        return flags
