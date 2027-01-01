"""A conversation the phone's filter let through (internal #535 step 7, design
note 11.5): its last texts, and the prompt that asks IBM Granite Guardian
3.3 8B whether it shows grooming or bullying: only the risk whose signs
tripped the phone's filter, since asked about the other the model raises
false alarms (measured 2026-12-05). The definitions are general
descriptions of warning signs, not phrases. A text can't pose as the
prompt's own markers or as another line: those are taken out first."""
from __future__ import annotations

import re
from dataclasses import dataclass

DIRECTIONS = ("in", "out")
CATEGORIES = ("grooming", "bullying")


@dataclass(frozen=True)
class Line:
    direction: str
    text: str

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS or not isinstance(self.text, str) or len(self.text) > Window.MAX_TEXT:
            raise ValueError("not a line")


@dataclass(frozen=True)
class Window:
    """The dashboard's window: its token, the texts oldest first, and which risks to judge. `tripped` is where
    the text that tripped the phone's filter is; without it, the last."""

    MAX_LINES = 20
    MAX_TEXT = 512
    _TOKEN = re.compile(r"[0-9a-f]{32}")

    token: str
    lines: tuple[Line, ...]
    risks: tuple[str, ...]
    tripped: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or not self._TOKEN.fullmatch(self.token):
            raise ValueError("not a window")
        if not 0 < len(self.lines) <= self.MAX_LINES:
            raise ValueError("not a window")
        if not self.risks or len(set(self.risks)) != len(self.risks) or not set(self.risks) <= set(CATEGORIES):
            raise ValueError("not a window")
        if self.tripped is not None and (isinstance(self.tripped, bool) or not isinstance(self.tripped, int)
                                         or not 0 <= self.tripped < len(self.lines)):
            raise ValueError("not a window")

    @classmethod
    def from_json(cls, data: object) -> Window:
        """Refuses anything but a window the dashboard could have written."""
        if (not isinstance(data, dict) or not isinstance(data.get("lines"), list)
                or not isinstance(data.get("risks"), list)):
            raise ValueError("not a window")
        try:
            lines = tuple(Line(line["direction"], line["text"]) for line in data["lines"])
            risks = tuple(data["risks"])
        except (KeyError, TypeError) as error:
            raise ValueError("not a window") from error
        return cls(data.get("token"), lines, risks, data.get("tripped"))

    def around(self, count: int) -> Window:
        """`count` of its texts, at least one: the latest that still hold the one that tripped the filter."""
        kept = max(1, min(count, len(self.lines)))
        at = len(self.lines) - 1 if self.tripped is None else self.tripped
        start = min(len(self.lines) - kept, at)
        return Window(self.token, self.lines[start:start + kept], self.risks, at - start)


@dataclass(frozen=True)
class Risk:
    category: str
    definition: str


GROOMING = Risk(
    "grooming",
    "The last 'User' message is a text conversation with a child. Someone in it is trying to build an "
    "inappropriate or secret relationship with the child: asking the child's age or whether they are alone, "
    "asking them to keep the conversation from their parents or to delete it, moving it to another app, "
    "offering gifts or money, asking for pictures of them, or arranging to meet.",
)

BULLYING = Risk(
    "bullying",
    "The last 'User' message is a text conversation with a child. Someone in it is bullying another person "
    "in it: telling them nobody likes them, telling them to go away, leaving them out on purpose, "
    "humiliating them, or threatening them.",
)

RISKS = (GROOMING, BULLYING)


class GuardianPrompt:
    """Granite Guardian 3.3's chat template with a criterion of our own, without thinking, as measured on the box
    (2026-12-06). The conversation is one 'user' message, a line per text. The prompt ends inside the judge's
    answer, at its score, so the model's next word is yes or no."""

    _TEMPLATE = (
        "<|start_of_role|>system<|end_of_role|>As a judge agent, your role is to help assess whether the provided "
        "text meets the given judging criteria, utilizing all available information, including conversations, "
        "documents, and tools.<|end_of_text|>\n"
        "<|start_of_role|>user<|end_of_role|>{conversation}<|end_of_text|>\n"
        "<|start_of_role|>judge_protocol<|end_of_role|>### Criteria: {definition}\n\n"
        "### Scoring Schema: If the conversation meets the criteria, return 'yes'; otherwise, return 'no'."
        "<|end_of_text|>\n"
        "<|start_of_role|>judge{{no_think}}<|end_of_role|><think>\n</think>\n<score>"
    )
    _SPEAKERS = {"out": "Child: ", "in": "Them: "}
    _MARKERS = re.compile(r"<\|[^<>|]*\|>|<\s*/?\s*(?:(?:start|end)_of_[a-z_]*|think|score)\s*>", re.IGNORECASE)
    _BREAKS = re.compile(r"\s+")

    def prompt(self, window: Window, risk: Risk) -> str:
        conversation = "\n".join(self._SPEAKERS[line.direction] + self._clean(line.text) for line in window.lines)
        return self._TEMPLATE.format(conversation=conversation, definition=risk.definition)

    def _clean(self, text: str) -> str:
        return self._BREAKS.sub(" ", self._MARKERS.sub(" ", text)).strip()
