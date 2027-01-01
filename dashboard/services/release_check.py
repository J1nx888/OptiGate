"""The newest OptiGate release on GitHub, for the update notice (internal #749).

One unauthenticated request to GitHub's API: GitHub sees the box's public
address and nothing else. Nothing in the answer is trusted beyond showing
it: the box upgrades only to a tag the host's upgrade service checks itself."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from release_version import Version

API_URL = "https://api.github.com/repos/{owner}/{name}/releases/latest"
TIMEOUT_SECONDS = 15.0
MAX_ANSWER_BYTES = 1024 * 1024
MAX_NOTES_CHARACTERS = 20_000
APK_SUFFIX = ".apk"
_NOT_FOUND = 404

_GITHUB = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"(?P<owner>[A-Za-z0-9-]+)/(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?"
)


class ReleaseCheckError(RuntimeError):
    """The check failed; the message is shown on the card."""


@dataclass(frozen=True)
class LatestRelease:
    """What the notice shows about the newest release."""

    version: str
    published_at: str | None
    notes: str
    url: str
    has_apk: bool

    def __post_init__(self) -> None:
        if Version.parse(self.version) is None:
            raise ValueError(f"not a release version: {self.version!r}")

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, value: object) -> LatestRelease | None:
        if not isinstance(value, dict):
            return None
        try:
            return cls(
                version=str(value["version"]),
                published_at=value.get("published_at"),
                notes=str(value.get("notes", "")),
                url=str(value.get("url", "")),
                has_apk=value.get("has_apk") is True,
            )
        except (KeyError, ValueError):
            return None


class GitHubRepository:
    """A repository on GitHub, from a checkout's origin URL."""

    def __init__(self, owner: str, name: str) -> None:
        if not owner or not name:
            raise ValueError("GitHubRepository needs an owner and a name")
        self.owner = owner
        self.name = name

    @classmethod
    def from_origin(cls, origin: object) -> GitHubRepository | None:
        match = _GITHUB.fullmatch(origin) if isinstance(origin, str) else None
        if match is None or not match["name"].strip("."):
            return None
        return cls(match["owner"], match["name"])


PAGE_PREFIX = "https://github.com/"


class GitHubReleases:
    """Asks GitHub for a repository's latest release."""

    def __init__(self, opener=None) -> None:
        self._opener = opener or build_opener(ProxyHandler({}))

    def latest(self, repository: GitHubRepository) -> LatestRelease:
        request = Request(
            API_URL.format(owner=repository.owner, name=repository.name),
            headers={"Accept": "application/vnd.github+json", "User-Agent": "OptiGate"},
        )

        try:
            with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                answer = json.loads(response.read(MAX_ANSWER_BYTES).decode("utf-8"))
        except HTTPError as exc:
            if exc.code == _NOT_FOUND:
                raise ReleaseCheckError("GitHub has no release for this repository yet") from None
            raise ReleaseCheckError(f"GitHub answered HTTP {exc.code}") from None
        except (URLError, OSError, HTTPException) as exc:
            raise ReleaseCheckError(f"GitHub couldn't be reached: {getattr(exc, 'reason', exc)}") from None
        except (UnicodeDecodeError, ValueError):
            raise ReleaseCheckError("GitHub's answer wasn't readable") from None

        return self._release(answer)

    @staticmethod
    def _release(answer: object) -> LatestRelease:
        if not isinstance(answer, dict):
            raise ReleaseCheckError("GitHub's answer wasn't readable")

        version = Version.from_tag(answer.get("tag_name"))
        if version is None:
            raise ReleaseCheckError(f"the latest release's tag {str(answer.get('tag_name'))[:40]!r} isn't a version")

        assets = answer.get("assets") if isinstance(answer.get("assets"), list) else []
        names = [str(asset.get("name", "")) for asset in assets if isinstance(asset, dict)]

        return LatestRelease(
            version=str(version),
            published_at=answer.get("published_at") if isinstance(answer.get("published_at"), str) else None,
            notes=str(answer.get("body") or "")[:MAX_NOTES_CHARACTERS],
            url=GitHubReleases._page(answer.get("html_url")),
            has_apk=any(name.lower().endswith(APK_SUFFIX) for name in names),
        )

    @staticmethod
    def _page(url: object) -> str:
        """The release's page, only ever a GitHub address: the card links to it."""
        return url if isinstance(url, str) and url.startswith(PAGE_PREFIX) else ""
