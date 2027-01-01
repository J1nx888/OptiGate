"""Safety scanning's word list on the box (internal #534 step 4d; android
core/WordList.kt, which this follows exactly, and the same file,
android/app/src/main/assets/safety/words.txt, built by safety-models/words.py):
each line a category and an entry of one or more words. An entry matches
whole words only, however they are spelled, with spaces missing between
its words or, if it is long enough to be told from an accident, added
inside them. What lies inside an `except` entry doesn't count. A `mild`
entry flags nothing: like profanity, it is only left out of what the abuse
model reads."""
from __future__ import annotations

import re
from dataclasses import dataclass

from safety_worker.spelling import WordSpelling

# The most serious first (dashboard/services/safety_categories.py).
ORDER = ("self_harm", "nudity", "sexual_talk", "grooming", "violence", "bullying", "weapons", "drugs", "profanity")
BULLYING = "bullying"
PROFANITY = "profanity"
SEXUAL_TALK = "sexual_talk"


@dataclass(frozen=True)
class Entry:
    category: str
    words: tuple[str, ...]

    @property
    def compact(self) -> str:
        return "".join(self.words)


@dataclass(frozen=True)
class Hit:
    entry: Entry
    first: int
    last: int

    def inside(self, other: "Hit") -> bool:
        return other.first <= self.first and self.last <= other.last


@dataclass(frozen=True)
class Match:
    """What a text has of the list, and its words without the swearing."""
    categories: frozenset[str]
    clean: str


class WordList:

    # Shorter ones would match other words once i and l are the same.
    FOLDED_LENGTH = 4
    # Shorter ones would match across the words of an ordinary sentence.
    JOINED_LENGTH = 8
    SPELLED_OUT = 3

    _EXCEPT = "except"
    _MILD = "mild"
    _SWEARING = frozenset((_MILD, PROFANITY, SEXUAL_TALK))
    _KNOWN = frozenset((*ORDER, _EXCEPT, _MILD))
    _PLAIN = re.compile(r"[a-z0-9]+")
    _FIELDS = 2
    # Kotlin's lineSequence().
    _LINES = re.compile(r"\r\n|\n|\r")

    def __init__(self, lines: list[tuple[str, str]]) -> None:
        self._entries = [Entry(category, tuple(entry.split(" "))) for category, entry in lines]
        if not any(entry.category in ORDER for entry in self._entries):
            raise ValueError("a word list without entries")
        if not all(entry.category in self._KNOWN and all(self._PLAIN.fullmatch(word) for word in entry.words)
                   for entry in self._entries):
            raise ValueError("an entry the worker can't match")
        self._plain = self._index(self._entries, lambda compact: compact)
        self._folded = self._index([entry for entry in self._entries if len(entry.compact) >= self.FOLDED_LENGTH],
                                   WordSpelling.fold)
        self._longest = max(len(entry.compact) for entry in self._entries)

    @classmethod
    def parse(cls, text: str) -> "WordList":
        lines = []
        for line in cls._LINES.split(text):
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) != cls._FIELDS:
                raise ValueError("a line is a category and an entry")
            lines.append((parts[0], parts[1]))
        return cls(lines)

    def match(self, text: str) -> Match:
        spelling = WordSpelling(text)
        as_it_is = spelling.plain()
        hits = [self._found(words, self._plain) for words in as_it_is]
        disguised = [hit for words in spelling.folded() for hit in self._found(words, self._folded)]
        categories = frozenset(hit.entry.category for hit in [*(hit for found in hits for hit in found), *disguised]
                               if hit.entry.category in ORDER)
        return Match(categories, self._clean(text, as_it_is[0], hits[0]))

    @staticmethod
    def _index(entries: list[Entry], key) -> dict[str, list[Entry]]:
        index: dict[str, list[Entry]] = {}
        for entry in entries:
            index.setdefault(key(entry.compact), []).append(entry)
        return index

    def _found(self, words: list[str], index: dict[str, list[Entry]]) -> list[Hit]:
        hits = [hit for start in range(len(words)) for hit in self._starting_at(start, words, index)]
        excepted = [hit for hit in hits if hit.entry.category == self._EXCEPT]
        return [hit for hit in hits if not any(hit.inside(other) for other in excepted)]

    def _starting_at(self, start: int, words: list[str], index: dict[str, list[Entry]]) -> list[Hit]:
        hits = []
        joined = ""
        for end in range(start, len(words)):
            joined += words[end]
            if len(joined) > self._longest:
                break
            for entry in index.get(joined, ()):
                if self._fits(entry, words[start:end + 1]):
                    hits.append(Hit(entry, start, end))
        return hits

    def _fits(self, entry: Entry, words: list[str]) -> bool:
        """The entry's own words; else its spaces were lost or added, so it must be long, or spelled out a letter at a time."""
        return ([len(word) for word in words] == [len(word) for word in entry.words]
                or len(entry.compact) >= self.JOINED_LENGTH
                or (len(words) >= self.SPELLED_OUT and all(len(word) == 1 for word in words)))

    def _clean(self, text: str, words: list[str], hits: list[Hit]) -> str:
        """The text as said when it has no swearing, so the abuse model reads it whole."""
        swearing = {at for hit in hits if hit.entry.category in self._SWEARING for at in range(hit.first, hit.last + 1)}
        if not swearing:
            return text
        return " ".join(word for at, word in enumerate(words) if at not in swearing)
