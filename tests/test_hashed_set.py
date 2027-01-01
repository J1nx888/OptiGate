"""common/hashed_set.py: the .hset files the OptiGate DNS App memory-maps (docs/backend/dns-plugin.md, "Category sets")."""
from __future__ import annotations

import os
import stat
import struct

import pytest

import hashed_set
from hashed_set_reader import HashedSetReader

# Also pinned by dns-plugin's NameHashTests: the plugin must hash a name exactly like this.
GOLDEN = [
    ("tiktok.com", 0x154CF1B733D078),
    ("app-measurement.com", 0x5278E3F7E95D80),
    ("bigsite.example", 0x003F8DDA945156),
]


@pytest.mark.parametrize(("name", "hash56"), GOLDEN)
def test_a_name_hashes_to_the_first_seven_bytes_of_its_sha256(name, hash56):
    assert hashed_set.SetEntry(name).hash56 == hash56


@pytest.mark.parametrize("name", ["", "TikTok.com", "tiktok.com.", r"tiktok\.com"])
def test_a_name_that_is_not_normalized_is_refused(name):
    with pytest.raises(ValueError):
        hashed_set.SetEntry(name).hash56


def test_an_entry_carries_its_flags_in_the_low_byte():
    assert hashed_set.SetEntry("tiktok.com").value == 0x154CF1B733D078 << 8
    assert hashed_set.SetEntry("tiktok.com", hashed_set.FLAG_EXACT | hashed_set.FLAG_ALLOW).value == (0x154CF1B733D078 << 8) | 0x03
    with pytest.raises(ValueError):
        hashed_set.SetEntry("tiktok.com", 0x100).value


def test_a_written_set_is_the_header_then_sorted_unique_little_endian_entries(tmp_path):
    path = tmp_path / "category-3.hset"

    count = hashed_set.HashedSetWriter(str(path)).write(5000000001, [3, 1, 2, 2])

    assert count == 3
    assert path.read_bytes() == b"OGHSET01" + struct.pack("<QQQ", 5000000001, 3, 0) + struct.pack("<3Q", 1, 2, 3)
    assert hashed_set.SetFileHeader(str(path)).version() == 5000000001
    assert not (tmp_path / "category-3.hset.tmp").exists()
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o644


def test_a_version_the_plugin_cannot_read_as_a_signed_64_bit_number_is_refused(tmp_path):
    writer = hashed_set.HashedSetWriter(str(tmp_path / "category-3.hset"))

    for version in (-1, 2**63):
        with pytest.raises(ValueError):
            writer.write(version, [])


def test_read_version_is_none_for_a_missing_short_foreign_or_truncated_file(tmp_path):
    good = tmp_path / "good.hset"
    hashed_set.HashedSetWriter(str(good)).write(7, [1, 2])
    (tmp_path / "short.hset").write_bytes(b"OGHSET01")
    (tmp_path / "foreign.hset").write_bytes(b"NOTASET!" + good.read_bytes()[8:])
    (tmp_path / "truncated.hset").write_bytes(good.read_bytes()[:-1])

    assert hashed_set.SetFileHeader(str(good)).version() == 7
    for name in ("missing.hset", "short.hset", "foreign.hset", "truncated.hset"):
        assert hashed_set.SetFileHeader(str(tmp_path / name)).version() is None


def test_the_reader_finds_every_flag_of_a_name_and_nothing_for_a_name_not_listed(tmp_path):
    path = tmp_path / "filterlist-2.hset"
    hashed_set.HashedSetWriter(str(path)).write(9, [
        hashed_set.SetEntry("ads.example", hashed_set.FLAG_EXACT).value,
        hashed_set.SetEntry("ads.example", hashed_set.FLAG_ALLOW).value,
        hashed_set.SetEntry("tracker.example").value,
    ])

    reader = HashedSetReader(str(path))

    assert (reader.version, len(reader)) == (9, 3)
    assert reader.flags_for("ads.example") == [hashed_set.FLAG_EXACT, hashed_set.FLAG_ALLOW]
    assert reader.flags_for("tracker.example") == [0]
    assert reader.flags_for("example") == []
