"""common/atomic_file.py: whole-file replacement for files other processes read."""
from __future__ import annotations

import os
import stat

import pytest

from atomic_file import AtomicFile


def test_write_text_replaces_the_whole_file_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text("old content that is longer", encoding="utf-8")

    AtomicFile(str(path)).write_text("new\n")

    assert path.read_bytes() == b"new\n"
    assert not (tmp_path / "policy.json.tmp").exists()


def test_write_lines_ends_every_line_with_a_newline(tmp_path):
    path = tmp_path / "list.lst"

    AtomicFile(str(path)).write_lines(["a", "b"])

    assert path.read_bytes() == b"a\nb\n"


def test_the_file_gets_the_requested_mode_even_from_a_leftover_temp_file(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX permission bits")
    path = tmp_path / "policy.json"
    leftover = tmp_path / "policy.json.tmp"
    leftover.write_text("crashed", encoding="utf-8")
    os.chmod(leftover, 0o600)

    AtomicFile(str(path)).write_text("{}")

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o644


def test_an_empty_path_is_refused():
    with pytest.raises(ValueError):
        AtomicFile("")


def test_a_link_planted_under_the_temp_name_is_replaced_not_followed(tmp_path):
    if not hasattr(os, "symlink") or os.name != "posix":
        pytest.skip("symbolic links (the production folder is on Linux)")
    victim = tmp_path / "optigate.db"
    victim.write_bytes(b"household")
    os.symlink(victim, tmp_path / "category-3.hset.tmp")

    AtomicFile(str(tmp_path / "category-3.hset")).write_bytes(b"set")

    assert victim.read_bytes() == b"household"
    assert (tmp_path / "category-3.hset").read_bytes() == b"set"
    assert not os.path.islink(tmp_path / "category-3.hset")


def test_a_link_at_the_path_itself_is_replaced_not_written_through(tmp_path):
    if not hasattr(os, "symlink") or os.name != "posix":
        pytest.skip("symbolic links (the production folder is on Linux)")
    victim = tmp_path / "optigate.db"
    victim.write_bytes(b"household")
    os.symlink(victim, tmp_path / "policy.json")

    AtomicFile(str(tmp_path / "policy.json")).write_text("{}")

    assert victim.read_bytes() == b"household"
    assert not os.path.islink(tmp_path / "policy.json")
