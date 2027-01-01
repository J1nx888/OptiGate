"""The model files that ship, read from shipped.json (internal #534, design note 4.9):
which private release holds them, and each file's model, place (apk or box),
size and SHA-256. Shared by release.py, fetch.py and install_box.py.
"""

import json
import pathlib

from sources import Digest

HERE = pathlib.Path(__file__).parent
SHIPPED = HERE / "shipped.json"
SHIP_LIST = HERE / "ship.txt"
PLACES = ("apk", "box")


class ShippedFile:
    """One file of a release."""

    def __init__(self, file: str, model: str, where: str, size: int, sha256: str):
        if where not in PLACES:
            raise ValueError(f"{file}: where must be one of {PLACES}, not {where}")

        if len(sha256) != Digest.HEX_LENGTH or not set(sha256) <= Digest.HEX_DIGITS:
            raise ValueError(f"{file}: not a SHA-256: {sha256}")

        if size <= 0:
            raise ValueError(f"{file}: no size")

        self.file, self.model, self.where, self.size, self.sha256 = file, model, where, size, sha256

    def matches(self, path: pathlib.Path) -> bool:
        return path.is_file() and path.stat().st_size == self.size and Digest.of(path) == self.sha256

    def to_json(self) -> dict:
        return {"file": self.file, "model": self.model, "where": self.where, "bytes": self.size, "sha256": self.sha256}

    @classmethod
    def from_json(cls, item: dict) -> "ShippedFile":
        return cls(item["file"], item["model"], item["where"], item["bytes"], item["sha256"])


class Shipped:
    """shipped.json: the release tag and its files."""

    def __init__(self, release: str, files: list):
        if not release:
            raise ValueError("shipped.json names no release")

        names = [item.file for item in files]

        if len(names) != len(set(names)):
            raise ValueError("a file is listed twice")

        digests = [item.sha256 for item in files]

        # The box and the phone keep each file under its SHA-256: two files sharing one would be one file.
        if len(digests) != len(set(digests)):
            raise ValueError("two files share a SHA-256")

        self.release, self.files = release, files

    def of(self, where: str) -> list:
        return [item for item in self.files if item.where == where]

    def missing(self, folder: pathlib.Path, where: str) -> list:
        """The files of `where` that aren't in `folder` exactly as shipped."""
        return [item.file for item in self.of(where) if not item.matches(folder / item.file)]

    def text(self) -> str:
        document = {"release": self.release, "files": [item.to_json() for item in self.files]}

        return json.dumps(document, indent=2) + "\n"

    def write(self, path: pathlib.Path = SHIPPED) -> None:
        path.write_text(self.text(), encoding="utf-8", newline="\n")

    @classmethod
    def read(cls, path: pathlib.Path = SHIPPED) -> "Shipped":
        document = json.loads(path.read_text(encoding="utf-8"))

        return cls(document["release"], [ShippedFile.from_json(item) for item in document["files"]])


class ShipList:
    """ship.txt: which converted files ship, and where."""

    def __init__(self, path: pathlib.Path = SHIP_LIST):
        lines = path.read_text(encoding="utf-8").splitlines()

        self.places = dict(line.split() for line in lines if line.strip() and not line.startswith("#"))
