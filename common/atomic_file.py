#!/usr/bin/env python3
"""Replacing a file so a reader never sees half of it: write a temp file in the same directory,
then os.replace() it over the old one. A crash mid-write leaves the previous version in place.

Used by controller/sni_router_sync.py (sni-router's ACL files), controller/dns_policy.py (policy.json for
the OptiGate DNS App) and common/hashed_set.py (its category sets).
"""
from __future__ import annotations

import os
from typing import Iterable


class AtomicFile:
    """One file, always replaced whole, always left with the same permission mode."""

    def __init__(self, path: str, mode: int = 0o644) -> None:
        if not path:
            raise ValueError("AtomicFile needs a path")
        self._path = path
        self._mode = mode

    @property
    def path(self) -> str:
        return self._path

    def write_bytes(self, data: bytes) -> None:
        tmp_path = f"{self._path}.tmp"
        # The folder may be writable by a less trusted process (/config/dns is shared with the DNS
        # server, which parses LAN traffic as root). A leftover temp file is removed, never opened,
        # and the new one is created exclusively without following a link, so a link planted under
        # the temp name can't send this write to another file; the rename replaces a link at `path`
        # itself rather than its target.
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(tmp_path, flags, self._mode), "wb") as f:
            f.write(data)
            # os.open() applies the umask.
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), self._mode)

        if not hasattr(os, "fchmod"):
            os.chmod(tmp_path, self._mode)
        os.replace(tmp_path, self._path)

    def write_text(self, text: str) -> None:
        self.write_bytes(text.encode("utf-8"))

    def write_lines(self, lines: Iterable[str]) -> None:
        self.write_text("".join(f"{line}\n" for line in lines))

    @staticmethod
    def refuse_linked_directory(directory: str, contents: str) -> None:
        """For a folder a less trusted process can write: a link it put there must not send this
        process's writes and deletes into another folder. `contents` names them in the error."""
        if os.path.islink(directory):
            raise RuntimeError(f"{directory} is a link; {contents} are not written or removed through it")
