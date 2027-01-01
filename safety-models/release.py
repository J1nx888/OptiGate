"""Puts a converted set of safety scanning models into a new release (internal #534, README.md).

Reads ship.txt for the files that ship and where each goes, checks every
one against the manifest convert.py wrote, uploads them as the assets of a
new release in the repository --repo names (with gh, signed in as the owner),
and writes shipped.json. A release is never replaced: a new set gets a new
tag, so a box or an app still on the old set keeps working until it moves.

Usage: python release.py --tag models-2 --built <out>/phone --repo owner/name
"""

import argparse
import pathlib
import subprocess
import sys

# python -I leaves the script's own folder off the path.
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from shipped import ShipList, Shipped, ShippedFile  # noqa: E402
from sources import Digest  # noqa: E402


class BuiltManifest:
    """The manifest.txt convert.py wrote beside the files: each file's model, size and SHA-256."""

    def __init__(self, folder: pathlib.Path):
        lines = (folder / "manifest.txt").read_text(encoding="utf-8").splitlines()

        self.entries = {}

        for line in lines:
            if line.strip() and not line.startswith("#"):
                file, model, _license, size, sha256 = line.split()
                self.entries[file] = (model, int(size), sha256)


class Release:
    """One new release of the files ship.txt names, from one convert.py output."""

    def __init__(self, tag: str, built: pathlib.Path, ship: ShipList, repository: str):
        self.tag, self.built, self.ship, self.repository = tag, built, ship, repository

    def plan(self) -> Shipped:
        """What shipped.json will say; refuses a file that's missing or isn't what convert.py wrote."""
        manifest = BuiltManifest(self.built)

        files = []

        for file, where in self.ship.places.items():
            if file not in manifest.entries:
                raise RuntimeError(f"{file} isn't in {self.built / 'manifest.txt'}")

            model, size, sha256 = manifest.entries[file]
            path = self.built / file

            if not path.is_file() or path.stat().st_size != size or Digest.of(path) != sha256:
                raise RuntimeError(f"{file} doesn't match convert.py's manifest")

            files.append(ShippedFile(file, model, where, size, sha256))

        return Shipped(self.tag, files)

    def publish(self, shipped: Shipped) -> None:
        paths = [str(self.built / item.file) for item in shipped.files]
        notes = "Safety scanning models (internal #534). Checksums: safety-models/shipped.json."

        subprocess.run(
            ["gh", "release", "create", self.tag, *paths, "--repo", self.repository, "--title", self.tag, "--notes", notes],
            check=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tag", required=True, help="the new release's tag, e.g. models-2")
    parser.add_argument("--built", required=True, type=pathlib.Path, help="convert.py's <out>/phone folder")
    parser.add_argument("--repo", required=True, help="the repository that gets the release, e.g. owner/name")
    arguments = parser.parse_args()

    release = Release(arguments.tag, arguments.built, ShipList(), arguments.repo)

    shipped = release.plan()
    release.publish(shipped)
    shipped.write()

    print(f"released {arguments.tag}; commit safety-models/shipped.json", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
