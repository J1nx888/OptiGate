"""What Amazon says a book ID is: its title and edition (internal #612, owner,
2026-11-30). The dashboard only; nothing is allowed or refused by it.

One public address of Amazon's reader answers without a login. Only the ID
is sent: no cookie is kept, no redirect is followed, and the sender is
named OptiGate. Not `/sample/meta/with-fallback/`: for an ID Amazon doesn't
know, it answers about another product (capture K61).
"""
from __future__ import annotations

import http.client
import json
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from og_integrations.kindle.links import BookTitle
from og_integrations.kindle.paths import BookId


class LookupFailed(RuntimeError):
    """Amazon couldn't be asked, or answered something unexpected."""


@dataclass(frozen=True)
class Edition:
    """A book as Amazon describes it. An ID Amazon doesn't know has neither."""

    title: str = ""
    binding: str = ""

    # Editions whose ID approves nothing in the reader. One not listed passes.
    _NOT_FOR_THE_READER = frozenset({
        "paperback", "hardcover", "mass market paperback", "board book", "library binding", "spiral-bound",
        "audio cd", "audible audiobook",
    })

    @property
    def opens_in_the_reader(self) -> bool:
        return self.binding.lower() not in self._NOT_FOR_THE_READER

    @classmethod
    def from_answer(cls, answer: Any) -> Edition:
        if not isinstance(answer, dict) or not isinstance(answer.get("title"), str):
            raise LookupFailed("no title in Amazon's answer")

        binding = answer.get("binding")
        return cls(BookTitle.clean(answer["title"]), BookTitle.clean(binding) if isinstance(binding, str) else "")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (urllib's signature)
        return None


_OPENER = build_opener(ProxyHandler({}), _NoRedirect())


class Amazon:
    """Asks Amazon's reader about one ID."""

    _ADDRESS = "https://read.amazon.com/sample/meta/{asin}"
    _HEADERS = {"User-Agent": "OptiGate", "Accept": "application/json"}
    _TIMEOUT_SECONDS = 3.0
    _MAX_RESPONSE_BYTES = 256 * 1024

    def edition(self, asin: str) -> Edition:
        if not BookId.is_id(asin):
            raise ValueError("not a book ID")

        try:
            with _OPENER.open(Request(self._ADDRESS.format(asin=asin), headers=self._HEADERS),
                              timeout=self._TIMEOUT_SECONDS) as response:
                body = response.read(self._MAX_RESPONSE_BYTES)
        except HTTPError as error:
            if error.code == http.HTTPStatus.NOT_FOUND:
                return Edition()
            raise LookupFailed(f"Amazon answered HTTP {error.code}") from None
        except (URLError, OSError, http.client.HTTPException) as error:
            raise LookupFailed(f"could not reach Amazon ({type(error).__name__})") from None

        try:
            answer = json.loads(body)
        except ValueError:
            raise LookupFailed("Amazon's answer isn't JSON") from None
        return Edition.from_answer(answer)
