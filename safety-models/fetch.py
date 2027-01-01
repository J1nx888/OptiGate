"""Downloads the safety scanning model files that ship from their release (internal #534, internal #730, README.md).

Every file is checked against shipped.json (size and SHA-256) and refused if
it doesn't match; a file already there and matching isn't downloaded again.
CI runs it before building the APK (--where apk). The box's files are
fetched on a PC (--where box) and put on the box with install_box.py.

The release is in the public repository unless --repo or GITHUB_REPOSITORY
(set by GitHub Actions) names another. A token is used when there is one
(GH_TOKEN, GITHUB_TOKEN, or `gh auth token`): a private repository needs it,
the public one doesn't, so a box with no GitHub login downloads anonymously.

Usage: python fetch.py --where apk --out <folder> [--repo owner/name]
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

# python -I leaves the script's own folder off the path.
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from shipped import PLACES, Shipped  # noqa: E402

# Where public installs get the models (internal #730, owner 2026-12-15).
REPOSITORY = "J1nx888/OptiGate"
API = "https://api.github.com"


class Token:
    """A GitHub token, if there is one: a private repository needs it, the public one doesn't."""

    VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN")

    @classmethod
    def find(cls) -> str | None:
        for name in cls.VARIABLES:
            if os.environ.get(name):
                return os.environ[name]

        try:
            found = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
        except OSError:
            return None

        return found or None


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub sends an asset's bytes from another host; the token must not go there."""

    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class ReleaseAssets:
    """A release's assets, downloaded through GitHub's API."""

    CHUNK_BYTES = 1024 * 1024
    STALL_SECONDS = 60
    USER_AGENT = "optigate-safety-models/1"
    BINARY = "application/octet-stream"

    def __init__(self, repository: str, token: str | None):
        self.repository, self.token = repository, token
        self.opener = urllib.request.build_opener(_KeepRedirect)

    def urls(self, tag: str) -> dict:
        request = self._request(f"{API}/repos/{self.repository}/releases/tags/{tag}", "application/vnd.github+json")

        with self.opener.open(request, timeout=self.STALL_SECONDS) as response:
            release = json.load(response)

        return {asset["name"]: asset["url"] for asset in release["assets"]}

    def download(self, url: str, target: pathlib.Path) -> None:
        try:
            response = self.opener.open(self._request(url, self.BINARY), timeout=self.STALL_SECONDS)
        except urllib.error.HTTPError as redirect:
            if redirect.code not in (301, 302, 303, 307, 308):
                raise

            location = redirect.headers["Location"]
            response = urllib.request.urlopen(urllib.request.Request(location, headers={"User-Agent": self.USER_AGENT}),
                                              timeout=self.STALL_SECONDS)

        with response, target.open("wb") as out:
            shutil.copyfileobj(response, out, self.CHUNK_BYTES)

    def _request(self, url: str, accept: str) -> urllib.request.Request:
        headers = {"Accept": accept, "User-Agent": self.USER_AGENT}

        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        return urllib.request.Request(url, headers=headers)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--where", required=True, choices=PLACES)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPOSITORY))
    arguments = parser.parse_args()

    shipped = Shipped.read()
    wanted = [item for item in shipped.of(arguments.where) if not item.matches(arguments.out / item.file)]

    if not wanted:
        print(f"up to date  {arguments.out}", file=sys.stderr)
        return 0

    arguments.out.mkdir(parents=True, exist_ok=True)

    assets = ReleaseAssets(arguments.repo, Token.find())

    try:
        urls = assets.urls(shipped.release)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        print(f"no release {shipped.release} in {arguments.repo} (or it is private and no token can read it)",
              file=sys.stderr)
        return 1
    except urllib.error.URLError as error:
        print(f"can't reach GitHub: {error.reason}", file=sys.stderr)
        return 1

    for item in wanted:
        if item.file not in urls:
            raise RuntimeError(f"{shipped.release} has no {item.file}")

        partial = arguments.out / f"{item.file}.part"

        print(f"fetch   {item.file}", file=sys.stderr)
        assets.download(urls[item.file], partial)

        if not item.matches(partial):
            partial.unlink()
            raise RuntimeError(f"{item.file} from {shipped.release} doesn't match shipped.json")

        partial.replace(arguments.out / item.file)

    return 0


if __name__ == "__main__":
    sys.exit(main())
