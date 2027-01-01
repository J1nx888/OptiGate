"""Where each safety scanning model comes from (internal #534, design note section 6):
sources.txt read into objects, the license of each model, and the SHA-256 of
a file. Shared by convert.py (which needs PyTorch) and the scripts that don't.
"""

import hashlib
import pathlib

# The model each phone file belongs to, and that model's license (design note section 6).
LICENSES = {
    "marqo": "Apache-2.0",
    "nudenet": "AGPL-3.0",
    "siglip": "Apache-2.0",
    "ocr-tiny-det": "Apache-2.0",
    "ocr-tiny-rec": "Apache-2.0",
    "ocr-small-det": "Apache-2.0",
    "ocr-small-rec": "Apache-2.0",
    "hap": "Apache-2.0",
    "signs": "Apache-2.0",
}

HERE = pathlib.Path(__file__).parent
SOURCES = HERE / "sources.txt"


class Source:
    """One line of sources.txt: a file of a model, where it comes from, and its checksum."""

    UNKNOWN = "-"
    GITHUB_ASSET = "https://api.github.com/repos/"

    def __init__(self, line: str):
        self.model, self.origin, self.revision, self.path, self.sha256 = line.split()

        if self.model not in LICENSES:
            raise ValueError(f"no license recorded for {self.model}")

    @property
    def url(self) -> str:
        if self.origin.startswith("https://"):
            return self.origin

        return f"https://huggingface.co/{self.origin}/resolve/{self.revision}/{self.path}"

    @property
    def on_hugging_face(self) -> bool:
        return not self.origin.startswith("https://")

    @property
    def github_repository(self) -> str:
        """owner/name of a GitHub release asset's repository."""
        return "/".join(self.origin.removeprefix(self.GITHUB_ASSET).split("/")[:2])


class Sources:
    """sources.txt without comments or blank lines."""

    def __init__(self, path: pathlib.Path = SOURCES):
        lines = path.read_text(encoding="utf-8").splitlines()

        self.all = [Source(line) for line in lines if line.strip() and not line.startswith("#")]

    def of(self, model: str) -> list:
        return [source for source in self.all if source.model == model]


class Digest:
    """SHA-256 of a file, read in chunks."""

    CHUNK_BYTES = 1024 * 1024
    HEX_LENGTH = 64
    HEX_DIGITS = frozenset("0123456789abcdef")

    @staticmethod
    def of(path: pathlib.Path) -> str:
        sha = hashlib.sha256()

        with path.open("rb") as source:
            while chunk := source.read(Digest.CHUNK_BYTES):
                sha.update(chunk)

        return sha.hexdigest()
