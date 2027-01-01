#!/usr/bin/env python3
"""Hashed set files (.hset) the OptiGate DNS App memory-maps (docs/backend/dns-plugin.md,
"Category sets"): a 32-byte little-endian header (magic, version, entry count, reserved) and then
sorted, unique 64-bit entries. An entry's top 56 bits are the first 7 bytes of SHA-256 over a name,
its low 8 bits are flags. controller/dns_sets.py writes the category sets.
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from array import array
from typing import Iterable

from atomic_file import AtomicFile

MAGIC = b"OGHSET01"
HEADER_SIZE = 32
FLAG_EXACT = 1
FLAG_ALLOW = 2
FLAG_IMPORTANT = 4
# A filter list's $badfilter: the entry cancels, in every list, the entries for its name whose flags are its own
# without this one.
FLAG_BADFILTER = 8
# An entry's low byte holds its flags.
_FLAG_BITS = 8
_FLAG_MASK = 255

# The plugin reads a set's version as a signed 64-bit integer, from the header and from policy.json.
MAX_VERSION = 2**63 - 1

_HEADER = struct.Struct("<8sQQQ")
_ENTRY_SIZE = 8
# The entry's hash: the first 7 bytes (56 bits) of the SHA-256 digest.
_HASH_BYTES = 7


class SetEntry:
    """One set entry: a normalized name's hash with its flags (FLAG_EXACT, FLAG_ALLOW, FLAG_IMPORTANT,
    FLAG_BADFILTER).
    The name must already be lower case, without a trailing dot or backslashes."""

    def __init__(self, name: str, flags: int = 0) -> None:
        if not name or name != name.lower() or name.endswith(".") or "\\" in name:
            raise ValueError(f"not a normalized name: {name!r}")
        if not 0 <= flags <= _FLAG_MASK:
            raise ValueError(f"flags must fit in one byte: {flags!r}")

        self._hash56 = int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:_HASH_BYTES], "big")
        self._flags = flags

    @property
    def hash56(self) -> int:
        """The top 56 bits: the first 7 bytes of SHA-256 over the name's UTF-8, big-endian."""
        return self._hash56

    @property
    def value(self) -> int:
        return (self._hash56 << _FLAG_BITS) | self._flags


class SetFileHeader:
    """One set file's header, as the plugin checks it."""

    def __init__(self, path: str) -> None:
        self._path = path

    def version(self) -> int | None:
        """None when the file is missing, isn't a set file, or isn't as long as its header's entry
        count says (the plugin refuses such a file)."""
        try:
            with open(self._path, "rb") as f:
                header = f.read(HEADER_SIZE)
                size = os.fstat(f.fileno()).st_size
        except OSError:
            return None

        if len(header) < HEADER_SIZE:
            return None

        magic, version, count, _reserved = _HEADER.unpack(header)
        if magic != MAGIC or size != HEADER_SIZE + count * _ENTRY_SIZE:
            return None

        return version


class HashedSetWriter:
    """One set file, always replaced whole (common/atomic_file.py: temp file, rename, mode 0644)."""

    def __init__(self, path: str) -> None:
        self._file = AtomicFile(path)

    @property
    def path(self) -> str:
        return self._file.path

    def write(self, version: int, entries: Iterable[int]) -> int:
        """Writes `entries` sorted and without duplicates under `version`; returns how many there are."""
        if not 0 <= version <= MAX_VERSION:
            raise ValueError(f"a set version must be 0 to 2**63 - 1: {version!r}")

        packed = array("Q")
        previous = None
        for value in sorted(entries):
            if value != previous:
                packed.append(value)  # OverflowError for anything but an unsigned 64-bit integer
                previous = value

        if sys.byteorder == "big":
            packed.byteswap()

        self._file.write_bytes(_HEADER.pack(MAGIC, version, len(packed), 0) + packed.tobytes())
        return len(packed)
