#!/usr/bin/env python3
"""A filter list's pre-parsing directives (docs/features/filter-lists.md, "Includes and conditions"),
applied before common/filterlist_parser.py reads the list:

    !#include <path>    another file of the list, read in place of this line: a relative path in the
                        list's own directory, fetched like the list itself, nested at most
                        MAX_INCLUDE_DEPTH deep, MAX_TOTAL_BYTES for the list and its includes together,
                        none started after MAX_INCLUDE_SECONDS.
                        A list without an address (a local list) keeps the line, and the parser counts
                        it as include_local.
    !#if <condition>    the lines up to the matching !#else or !#endif apply only when the condition
    !#else              holds in a fixed environment, uBlock Origin on desktop Chromium: ext_ublock and
    !#endif             env_chromium are true, every other name is false. !, &&, || and parentheses
                        work; a condition that doesn't parse leaves out its whole block.

Excluded lines stay in the text, so a line number names the same line before and after; their numbers
are returned for the parser to leave out. An include the list can't have (outside its directory, a
cycle, too deep, too big, too slow) raises IncludeError, and a failed fetch raises the fetch's own
error, so the caller keeps the list's previous files. Pure apart from the injected fetch.
"""
from __future__ import annotations

import codecs
import re
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin, urlsplit

# uBlock Origin on desktop Chromium; every other !#if name is false.
TRUE_CONDITIONS = frozenset({"ext_ublock", "env_chromium"})

# How deep includes may nest below the list, and how much text the list and its includes may hold.
MAX_INCLUDE_DEPTH = 3
MAX_TOTAL_BYTES = 64 * 1024 * 1024
# How long a list's includes may take together; each file has its own limit as well (common/timed_download.py).
MAX_INCLUDE_SECONDS = 600.0

# An !#include line with a path; the parser counts one it is given as include_local.
INCLUDE_LINE = re.compile(r"!#include\s+\S")

_DIRECTIVE = re.compile(r"!#(include|if|else|endif)(?:\s+(.*))?")
_TOKEN = re.compile(r"\s*(\|\||&&|[!()]|\w+)")
_NAME = re.compile(r"\w+")
_BOM = codecs.BOM_UTF8.decode("utf-8")


class IncludeError(ValueError):
    """An !#include the list can't have: outside the list's directory, a cycle, too deep, too big or too slow."""


@dataclass(frozen=True)
class ExpandedList:
    """A list after its directives: the text with every include in place, the numbers (from 1) of the
    lines a condition leaves out, and the address of every included file in the order read."""

    text: str
    excluded: frozenset[int]
    includes: tuple[str, ...]


class Condition:
    """Evaluates an !#if condition: names joined by !, && and || (&& binds tighter), with parentheses."""

    def __init__(self, true_names: frozenset[str] = TRUE_CONDITIONS) -> None:
        self._true_names = frozenset(true_names)

    def holds(self, text: str) -> bool | None:
        """Whether the condition holds; None when it doesn't parse."""
        tokens: list[str] = []
        position, text = 0, text.rstrip()
        while position < len(text):
            match = _TOKEN.match(text, position)
            if match is None:
                return None
            tokens.append(match.group(1))
            position = match.end()

        try:
            return _ConditionReader(tokens, self._true_names).read()
        except (_Malformed, RecursionError):
            return None


class _Malformed(Exception):
    """A condition that doesn't parse."""


class _ConditionReader:
    """One condition's tokens, read left to right."""

    def __init__(self, tokens: list[str], true_names: frozenset[str]) -> None:
        self._tokens = tokens
        self._true_names = true_names
        self._position = 0

    def read(self) -> bool:
        value = self._any()
        if self._position != len(self._tokens):
            raise _Malformed()
        return value

    def _any(self) -> bool:
        value = self._all()
        while self._take("||"):
            value = self._all() or value
        return value

    def _all(self) -> bool:
        value = self._one()
        while self._take("&&"):
            value = self._one() and value
        return value

    def _one(self) -> bool:
        if self._take("!"):
            return not self._one()

        if self._take("("):
            value = self._any()
            if not self._take(")"):
                raise _Malformed()
            return value

        if self._position == len(self._tokens) or not _NAME.fullmatch(self._tokens[self._position]):
            raise _Malformed()
        self._position += 1
        return self._tokens[self._position - 1] in self._true_names

    def _take(self, token: str) -> bool:
        if self._position < len(self._tokens) and self._tokens[self._position] == token:
            self._position += 1
            return True
        return False


class _Block:
    """One open !#if block: whether the branch the reader is in applies."""

    def __init__(self, holds: bool | None) -> None:
        self._holds = holds
        self._in_else = False
        self._broken = holds is None

    @property
    def applies(self) -> bool:
        return not self._broken and self._holds != self._in_else

    def switch(self) -> None:
        """At its !#else. A second !#else leaves out the rest of the block."""
        self._broken = self._broken or self._in_else
        self._in_else = True


class ListPreprocessor:
    """Applies a list's !#include and !#if directives (see the module docstring). `fetch(url) -> str`
    reads an include the way the list itself is read; the controller passes category_fetch._fetch."""

    def __init__(
        self,
        fetch: Callable[[str], str],
        condition: Condition | None = None,
        max_depth: int = MAX_INCLUDE_DEPTH,
        max_bytes: int = MAX_TOTAL_BYTES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_depth < 0 or max_bytes <= 0:
            raise ValueError(f"include limits must be positive, got depth {max_depth} and {max_bytes} bytes")
        self._fetch = fetch
        self._condition = condition if condition is not None else Condition()
        self._max_depth = max_depth
        self._max_bytes = max_bytes
        self._clock = clock

    def expand(self, text: str, url: str | None) -> ExpandedList:
        """`text` with its directives applied; `url` is where it came from, None for a local list."""
        expansion = _Expansion(self._fetch, self._condition, self._max_depth, self._max_bytes, self._clock)
        return expansion.run(text, url)


class _Expansion:
    """One list's expansion: the lines written so far, which of them are left out, and the files read."""

    def __init__(
        self, fetch: Callable[[str], str], condition: Condition, max_depth: int, max_bytes: int,
        clock: Callable[[], float],
    ) -> None:
        self._fetch = fetch
        self._condition = condition
        self._max_depth = max_depth
        self._max_bytes = max_bytes
        self._lines: list[str] = []
        self._excluded: set[int] = set()
        self._includes: list[str] = []
        self._read: set[str] = set()
        self._bytes = 0
        self._clock = clock
        self._ends_at = clock() + MAX_INCLUDE_SECONDS

    def run(self, text: str, url: str | None) -> ExpandedList:
        self._bytes = len(text.encode("utf-8"))
        if url is not None:
            self._read.add(url)
        self._add(text, url, (url,) if url is not None else ())
        return ExpandedList("\n".join(self._lines), frozenset(self._excluded), tuple(self._includes))

    def _add(self, text: str, url: str | None, chain: tuple[str, ...]) -> None:
        """Writes one file's lines; `chain` holds the files that led to it, the list first."""
        blocks: list[_Block] = []
        for line in text.removeprefix(_BOM).splitlines():
            directive = _DIRECTIVE.fullmatch(line.strip())
            name = directive.group(1) if directive else None
            excluded = not all(block.applies for block in blocks)

            if name == "include" and directive.group(2) and url is not None and not excluded:
                self._include(directive.group(2).split()[0], url, chain)
                continue

            if name == "if":
                blocks.append(_Block(self._condition.holds(directive.group(2) or "")))
            elif name == "else" and blocks:
                blocks[-1].switch()
            elif name == "endif" and blocks:
                blocks.pop()
            elif excluded:
                self._excluded.add(len(self._lines) + 1)
            self._lines.append(line)

    def _include(self, path: str, base: str, chain: tuple[str, ...]) -> None:
        address = self._address(path, base, chain[0])
        if address in chain:
            raise IncludeError(f"{base}: !#include {path} includes a file that includes it")
        if len(chain) > self._max_depth:
            raise IncludeError(f"{base}: !#include {path} nests more than {self._max_depth} deep")
        if address in self._read:
            return  # already read once: its rules are in the text
        if self._clock() >= self._ends_at:
            raise IncludeError(f"the files {chain[0]} includes took more than {MAX_INCLUDE_SECONDS:.0f} seconds")

        text = self._fetch(address)
        self._bytes += len(text.encode("utf-8"))
        if self._bytes > self._max_bytes:
            raise IncludeError(f"{chain[0]} and its includes hold more than {self._max_bytes} bytes")

        self._read.add(address)
        self._includes.append(address)
        self._add(text, address, (*chain, address))

    @staticmethod
    def _address(path: str, base: str, top: str) -> str:
        """`path` resolved against the including file. Only a relative path in the list's own directory
        (or below it) is allowed, so a list can't pull in another publisher's file on the same host: no
        "..", and no "%" escape a server could decode into one."""
        try:
            parts = urlsplit(path)
        except ValueError:
            raise IncludeError(f"{base}: !#include {path} isn't an address") from None

        relative = not (parts.scheme or parts.netloc or path.startswith("/"))
        if not relative or ".." in path or any(c in path for c in "\\%"):
            raise IncludeError(f"{base}: !#include {path} isn't a path in the list's own directory")

        address = urljoin(base, path)
        directory = urljoin(top, ".")
        here, there = urlsplit(address), urlsplit(top)
        if (here.scheme, here.netloc) != (there.scheme, there.netloc) or not address.startswith(directory):
            raise IncludeError(f"{base}: !#include {path} isn't a path in the list's own directory")
        return address
