"""Downloads the benchmark's models into /data, checked by SHA-256.

Usage: python3 /opt/bench/fetch.py [--with-guardian] [--only <model file>]...
"""

import argparse
import hashlib
import pathlib
import sys
import urllib.request

MANIFEST = pathlib.Path("/opt/bench/manifest.txt")
DATA = pathlib.Path("/data")


class Entry:
    """One line of the manifest: a file, what it is for, and its checksum."""

    def __init__(self, line: str):
        name, kind, sha256, url = line.split()

        if len(sha256) != Downloader.SHA256_HEX_LENGTH:
            raise ValueError(f"bad checksum for {name}")

        self.name = name
        self.kind = kind
        self.sha256 = sha256
        self.url = url

    @property
    def path(self) -> pathlib.Path:
        return DATA / self.name


class Manifest:
    """The manifest's entries, without comments or blank lines."""

    def __init__(self, source: pathlib.Path):
        lines = source.read_text().splitlines()

        self.entries = [Entry(line) for line in lines if line.strip() and not line.startswith("#")]

    def wanted(self, with_guardian: bool, only: list) -> list:
        if not only:
            return [entry for entry in self.entries if with_guardian or entry.kind != "guardian"]

        unknown = set(only) - {entry.name for entry in self.entries}

        if unknown:
            raise ValueError(f"not in the manifest: {', '.join(sorted(unknown))}")

        return [entry for entry in self.entries if entry.name in only]


class Downloader:
    """Fetches a file to a temporary name and keeps it only if the checksum matches."""

    SHA256_HEX_LENGTH = 64
    CHUNK_BYTES = 1024 * 1024
    USER_AGENT = "optigate-safety-bench/1"

    def verified(self, entry: Entry) -> bool:
        return entry.path.exists() and self.digest(entry.path) == entry.sha256

    def fetch(self, entry: Entry) -> None:
        if self.verified(entry):
            print(f"ok      {entry.name}", file=sys.stderr)
            return

        partial = entry.path.with_suffix(entry.path.suffix + ".part")

        request = urllib.request.Request(entry.url, headers={"User-Agent": self.USER_AGENT})

        print(f"fetch   {entry.name}", file=sys.stderr)

        with urllib.request.urlopen(request) as response, partial.open("wb") as out:
            while chunk := response.read(self.CHUNK_BYTES):
                out.write(chunk)

        actual = self.digest(partial)

        if actual != entry.sha256:
            partial.unlink()
            raise RuntimeError(f"checksum mismatch for {entry.name}: {actual}")

        partial.rename(entry.path)

    def digest(self, path: pathlib.Path) -> str:
        sha = hashlib.sha256()

        with path.open("rb") as source:
            while chunk := source.read(self.CHUNK_BYTES):
                sha.update(chunk)

        return sha.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-guardian", action="store_true", help="also fetch the 5 GB Granite Guardian model")
    parser.add_argument("--only", action="append", default=[], help="fetch just this model (repeatable)")
    arguments = parser.parse_args()

    downloader = Downloader()

    for entry in Manifest(MANIFEST).wanted(arguments.with_guardian, arguments.only):
        downloader.fetch(entry)

    return 0


if __name__ == "__main__":
    sys.exit(main())
