"""The ways a text may be spelled, as the phone reads them (internal #534 step 4d;
android core/WordSpelling.kt, which this follows exactly): each as words of
plain letters and digits, as it is; with the digits and marks that stand
for letters as those letters, and i, l and 1 as one letter; and each of
these with a letter repeated three times or more written once, or twice."""
from __future__ import annotations

import re
import unicodedata


class WordSpelling:

    _APOSTROPHES = frozenset("'\u2019`")
    _NON_SPACING_MARK = "Mn"
    _EDGES = "!|+"
    # The JVM's \s: ASCII white space only.
    _SPACES = re.compile(r"[ \t\n\x0b\f\r]+")
    _NOT_PLAIN = re.compile(r"[^a-z0-9]+")
    _REPEATED = re.compile(r"([a-z])\1{2,}")
    _ONCE = r"\1"
    _TWICE = r"\1\1"

    _STANDS_FOR = {
        "0": "o", "1": "l", "i": "l", "!": "l", "|": "l", "3": "e", "4": "a", "@": "a",
        "5": "s", "$": "s", "7": "t", "+": "t", "8": "b",
    }

    def __init__(self, text: str) -> None:
        decomposed = unicodedata.normalize("NFKD", text.lower())
        self._lowered = "".join(
            character for character in decomposed
            if character not in self._APOSTROPHES and unicodedata.category(character) != self._NON_SPACING_MARK
        )

    def plain(self) -> list[list[str]]:
        """As it is, and with its repeats shortened."""
        return self._shortened(self._lowered)

    def folded(self) -> list[list[str]]:
        """As one who stands digits and marks for letters means it."""
        words = [self.fold(word.strip(self._EDGES)) if self._has_letter(word) else word
                 for word in self._SPACES.split(self._lowered)]
        return self._shortened(" ".join(words))

    @classmethod
    def fold(cls, word: str) -> str:
        return "".join(cls._STANDS_FOR.get(character, character) for character in word)

    def _shortened(self, text: str) -> list[list[str]]:
        spellings = []
        for variant in (text, self._REPEATED.sub(self._ONCE, text), self._REPEATED.sub(self._TWICE, text)):
            words = self._words(variant)
            if words not in spellings:
                spellings.append(words)
        return spellings

    def _words(self, text: str) -> list[str]:
        return [word for word in self._NOT_PLAIN.split(text) if word]

    @staticmethod
    def _has_letter(word: str) -> bool:
        return any("a" <= character <= "z" for character in word)
