"""RoBERTa's byte-level BPE tokenizer (GPT-2's scheme) for
granite-guardian-hap-38m (internal #534 step 4d; android core/ByteLevelBpe.kt,
which this follows exactly): split the text into words, map each word's
UTF-8 bytes to printable characters, merge pairs by rank, look the pieces
up. `<s>` first and `</s>` last, as the model was trained."""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from functools import lru_cache


class UnicodeClass:
    """A regular-expression class of every character whose category starts with `prefix`
    (\\p{L}, \\p{N}), which Python's own re can't name."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix

    def ranges(self) -> str:
        parts = []
        start = None
        for point in range(sys.maxunicode + 2):
            inside = point <= sys.maxunicode and unicodedata.category(chr(point)).startswith(self._prefix)
            if inside and start is None:
                start = point
            elif not inside and start is not None:
                parts.append(f"\\U{start:08x}-\\U{point - 1:08x}")
                start = None
        return "".join(parts)


class ByteLevelBpe:

    VOCABULARY_FILE = "hap-vocab.json"
    MERGES_FILE = "hap-merges.txt"

    _START = "<s>"
    _END = "</s>"
    _UNKNOWN = "<unk>"
    _VERSION_LINE = "#version"
    _BYTE_VALUES = 256
    _CACHE_SIZE = 65536

    # Unicode's white space, spelled out, as the phone has it.
    _WHITE = "\\t\\n\\x0b\\f\\r \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000"

    def __init__(self, vocabulary: dict[str, int], merges: list[str]) -> None:
        pairs = [line.split(" ") for line in merges if line.strip() and not line.startswith(self._VERSION_LINE)]
        self._ranks = {(left, right): rank for rank, (left, right) in enumerate(pairs)}
        if not self._ranks:
            raise ValueError("no merges")
        self._vocabulary = vocabulary
        self._start = self._id(self._START)
        self._end = self._id(self._END)
        self._unknown = self._id(self._UNKNOWN)
        self._bytes = self._byte_characters()
        self._merge = lru_cache(maxsize=self._CACHE_SIZE)(self._merged)

    @classmethod
    def parse(cls, vocabulary_json: str, merges: str) -> "ByteLevelBpe":
        return cls(json.loads(vocabulary_json), merges.split("\n"))

    def encode(self, text: str) -> list[int]:
        pieces = [piece for word in _Words.pattern().findall(text) for piece in self._merge(self._printable(word))]
        return [self._start, *(self._vocabulary.get(piece, self._unknown) for piece in pieces), self._end]

    def _printable(self, word: str) -> str:
        return "".join(self._bytes[byte] for byte in word.encode("utf-8"))

    def _merged(self, word: str) -> tuple[str, ...]:
        symbols = list(word)
        while len(symbols) > 1:
            best = min(zip(symbols, symbols[1:]), key=lambda pair: self._ranks.get(pair, sys.maxsize))
            if best not in self._ranks:
                break
            symbols = self._joined(symbols, best)
        return tuple(symbols)

    @staticmethod
    def _joined(symbols: list[str], pair: tuple[str, str]) -> list[str]:
        result = []
        index = 0
        while index < len(symbols):
            if index < len(symbols) - 1 and symbols[index] == pair[0] and symbols[index + 1] == pair[1]:
                result.append(pair[0] + pair[1])
                index += 2
            else:
                result.append(symbols[index])
                index += 1
        return result

    def _id(self, token: str) -> int:
        if token not in self._vocabulary:
            raise ValueError(f"{token} isn't in the vocabulary")
        return self._vocabulary[token]

    @classmethod
    def _byte_characters(cls) -> list[str]:
        """GPT-2's bytes_to_unicode: printable bytes stand for themselves, the rest move above 255."""
        printable = {*range(ord("!"), ord("~") + 1), *range(ord("¡"), ord("¬") + 1), *range(ord("®"), ord("ÿ") + 1)}
        table = []
        shifted = 0
        for byte in range(cls._BYTE_VALUES):
            if byte in printable:
                table.append(chr(byte))
            else:
                table.append(chr(cls._BYTE_VALUES + shifted))
                shifted += 1
        return table


class _Words:
    """GPT-2's pre-tokenizer, built once."""

    _compiled: re.Pattern | None = None

    @classmethod
    def pattern(cls) -> re.Pattern:
        if cls._compiled is None:
            letters = UnicodeClass("L").ranges()
            numbers = UnicodeClass("N").ranges()
            white = ByteLevelBpe._WHITE
            cls._compiled = re.compile(
                f"'s|'t|'re|'ve|'m|'ll|'d| ?[{letters}]+| ?[{numbers}]+| ?[^{white}{letters}{numbers}]+"
                f"|[{white}]+(?![^{white}])|[{white}]+"
            )
        return cls._compiled
