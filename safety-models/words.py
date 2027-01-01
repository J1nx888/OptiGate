"""Builds safety scanning's word list (internal #534 step 3, design note 6) from the open lists pinned in word-sources.txt.

Checks each list's SHA-256, takes the parts the design note names, and
writes words.txt and words-licenses.txt into the app's assets. An entry in
word-drops.txt is left out: it keeps matching ordinary text.

Usage: python -I safety-models/words.py --lists <folder with the downloaded lists>
"""

import argparse
import csv
import hashlib
import io
import json
import pathlib
import re
import unicodedata

HERE = pathlib.Path(__file__).parent
ASSETS = HERE.parent / "android" / "app" / "src" / "main" / "assets" / "safety"

# Single words of the suicide-risk list match ordinary text thousands of times.
RISK_MIN_WORDS = 2

# Longer ones are several phrases run together.
MAX_WORDS = 8

# Which of its factors are read, and as what. The rest are feelings, health or who someone is.
RISK_FACTORS = {
    "Passive suicidal ideation": "self_harm",
    "Active suicidal ideation & suicidal planning": "self_harm",
    "Lethal means for suicide": "self_harm",
    "Direct self-injury": "self_harm",
    "Suicide exposure": "self_harm",
    "Other suicidal language": "self_harm",
    "Eating disorders": "self_harm",
    "Bullying": "bullying",
    "Sexual abuse & harassment": "sexual_talk",
    "Physical abuse & violence": "violence",
    "Alcohol use": "drugs",
    "Other substance use": "drugs",
}

# The teen list also republishes other papers' entries, whose own terms weren't checked.
TEEN_SOURCES = ("auerbach", "reddit", "low_2024")

# Profanity (owner, 2026-11-30): strong words and every slur. Milder ones are only
# taken out of a text before the abuse model reads it.
STRONG = 3
SLURS = ("racial", "lgbtq")
MILD = "mild"
# An exception whose star is a word of its own; the others are for matching inside words, which the app doesn't do.
OWN_WORD = re.compile(r"(^|\s)\*(\s|$)")
EXCEPT = "except"

LICENSES = (
    ("Youth Suicide Lexicon (github.com/pab2163/youth_suicide_lexicon)", "youth-LICENSE"),
    ("Suicide Risk Lexicon (github.com/danielmlow/construct-tracker)", "srl-LICENSE"),
    ("profanity-list (github.com/dsojevic/profanity-list)", "profanity-LICENSE"),
)


class Words:
    """A text as the app matches it: lowercase letters and digits, no accents or apostrophes."""

    @classmethod
    def plain(cls, text: str) -> str:
        text = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
        return " ".join(re.sub("[^a-z0-9 ]", " ", re.sub("['’`]", "", text)).split())


class Lists:
    """The downloaded lists, each as pinned."""

    def __init__(self, folder: pathlib.Path) -> None:
        self._folder = folder
        self._sums = {}
        for line in (HERE / "word-sources.txt").read_text(encoding="utf8").splitlines():
            if line and not line.startswith("#"):
                name, _repository, _revision, _path, sha256 = line.split()
                self._sums[name] = sha256

    def text(self, name: str) -> str:
        data = (self._folder / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != self._sums[name]:
            raise SystemExit(f"{name} isn't the pinned file")
        return data.decode("utf-8-sig")

    def rows(self, name: str) -> list[list[str]]:
        return list(csv.reader(io.StringIO(self.text(name))))


class Builder:
    """The entries of every list, by category."""

    def __init__(self, lists: Lists, drops: set[str]) -> None:
        self._lists = lists
        self._drops = drops
        self._entries: set[tuple[str, str]] = set()

    def build(self) -> str:
        self._teen()
        self._risk()
        self._profanity()
        return "".join(f"{category}\t{entry}\n" for category, entry in sorted(self._entries))

    def _add(self, category: str, entry: str) -> None:
        if 0 < len(entry.split()) <= MAX_WORDS and entry not in self._drops:
            self._entries.add((category, entry))

    def _teen(self) -> None:
        header, *rows = self._lists.rows("youth-tokens.csv")
        token, source = header.index("token"), header.index("source")
        for row in rows:
            if row[source] in TEEN_SOURCES:
                self._add("self_harm", Words.plain(row[token]))

    def _risk(self) -> None:
        header, *rows = self._lists.rows("srl.csv")
        missing = set(RISK_FACTORS) - set(header)
        if missing:
            raise SystemExit(f"not in the list: {sorted(missing)}")
        for factor, category in RISK_FACTORS.items():
            column = header.index(factor)
            for row in rows:
                entry = Words.plain(row[column])
                if len(entry.split()) >= RISK_MIN_WORDS:
                    self._add(category, entry)

    def _profanity(self) -> None:
        for item in json.loads(self._lists.text("profanity-en.json")):
            category = self._category(item)
            for form in item["match"].split("|"):
                # A star there says the letter before it may repeat, which the app's matching allows anyway.
                form = form.replace("*", "")
                self._add(category, Words.plain(form))
                for exception in item.get("exceptions", ()):
                    if OWN_WORD.search(exception):
                        self._add(EXCEPT, Words.plain(exception.replace("*", form)))

    @staticmethod
    def _category(item: dict) -> str:
        tags = item["tags"]
        if any(tag in SLURS for tag in tags):
            return "profanity"
        if item["severity"] < STRONG:
            return MILD
        return "sexual_talk" if "sexual" in tags else "profanity"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lists", type=pathlib.Path, required=True)
    lists = Lists(parser.parse_args().lists)
    drops = set((HERE / "word-drops.txt").read_text(encoding="utf8").splitlines())
    text = Builder(lists, drops).build()

    ASSETS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "words.txt").write_text(text, encoding="utf8", newline="\n")
    notices = [f"{name}, changed: part of it, normalised\n\n{lists.text(file)}" for name, file in LICENSES]
    (ASSETS / "words-licenses.txt").write_text("\n\n".join(notices), encoding="utf8", newline="\n")

    counts: dict[str, int] = {}
    for line in text.splitlines():
        category = line.split("\t")[0]
        counts[category] = counts.get(category, 0) + 1
    print(counts)


if __name__ == "__main__":
    main()
