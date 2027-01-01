"""What a video's sound says, judged as the phone judges a picture's words
(internal #534 step 4d; android core/PictureText.kt WordJudge): each line of the
transcript against the word list and, when the box has it, the abuse model
on what is left without the swearing. A phrase can run across two lines,
so each pair is judged too, and a category only the pair has marks both.
Every category is given; which a parent wants is the dashboard's to say."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from safety_worker.word_list import BULLYING, WordList


@dataclass(frozen=True)
class Segment:
    start_ms: int
    end_ms: int
    text: str
    categories: tuple[str, ...] = field(default=())

    def to_json(self) -> dict:
        return {"start_ms": self.start_ms, "end_ms": self.end_ms, "text": self.text,
                "categories": list(self.categories)}


class TranscriptJudge:

    # Measured on the phone 2026-11-30 (design note 13, 3c).
    ABUSE = 0.9

    def __init__(self, words: WordList, abuse: Callable[[str], float] | None) -> None:
        self._words = words
        self._abuse = abuse

    def judged(self, segments: list[Segment]) -> list[Segment]:
        own = [self._categories(segment.text) for segment in segments]
        found = [set(categories) for categories in own]
        for at in range(len(segments) - 1):
            together = self._categories(f"{segments[at].text} {segments[at + 1].text}")
            only_together = together - own[at] - own[at + 1]
            found[at] |= only_together
            found[at + 1] |= only_together
        return [Segment(segment.start_ms, segment.end_ms, segment.text, tuple(sorted(categories)))
                for segment, categories in zip(segments, found)]

    def _categories(self, text: str) -> set[str]:
        match = self._words.match(text)
        abusive = (self._abuse is not None and any(character.isalpha() for character in match.clean)
                   and self._abuse(match.clean) >= self.ABUSE)
        return set(match.categories) | ({BULLYING} if abusive else set())
