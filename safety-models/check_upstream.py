"""Says which safety scanning models have a newer version upstream than the one
sources.txt pins (internal #534, README.md "Updating a model").

Asks Hugging Face for each model repository's newest commit, and GitHub for
NudeNet's newest releases. Reads only; changes nothing.

Usage: python check_upstream.py
"""

import json
import pathlib
import sys
import urllib.request

# python -I leaves the script's own folder off the path.
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from sources import Sources  # noqa: E402

USER_AGENT = "optigate-safety-models/1"
NEWEST_RELEASES = 5


class Upstream:
    """The newest version each model's maintainers publish."""

    def __init__(self, opener=urllib.request.urlopen):
        self.opener = opener

    def hugging_face(self, repository: str) -> tuple:
        """The newest commit on the default branch, and when it was made."""
        model = self._json(f"https://huggingface.co/api/models/{repository}")

        return model["sha"], model.get("lastModified", "?")

    def github_releases(self, repository: str) -> list:
        releases = self._json(f"https://api.github.com/repos/{repository}/releases?per_page={NEWEST_RELEASES}")

        return [release["tag_name"] for release in releases]

    def _json(self, url: str):
        with self.opener(urllib.request.Request(url, headers={"User-Agent": USER_AGENT})) as response:
            return json.load(response)


def main() -> int:
    upstream = Upstream()
    seen = set()
    newer = 0

    for source in Sources().all:
        key = (source.model, source.origin)

        if key in seen:
            continue

        seen.add(key)

        if source.on_hugging_face:
            latest, when = upstream.hugging_face(source.origin)
            state = "pinned is newest" if latest == source.revision else f"NEWER {latest} ({when})"
        else:
            tags = upstream.github_releases(source.github_repository)
            state = "pinned is newest" if tags and tags[0] == source.revision else f"releases: {', '.join(tags)}"

        newer += not state.startswith("pinned")
        where = source.origin if source.on_hugging_face else source.github_repository
        print(f"{source.model:14} {where:45} {source.revision[:12]:12}  {state}")

    print(f"\n{newer} model source(s) to look at", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
