"""What a request to Amazon's web reader is, and which books it names
(internal #612, the internal design notes, "Reading the request" and "The
table").

A request that isn't plainly one of the known ones is refused, never
tidied up first: Amazon serves pages for many spellings of one address
(capture K10, K22), and the proxy must judge what Amazon is sent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import unquote_plus


class RequestKind(Enum):
    READER_PAGE = "reader_page"
    BOOK_CONTENT = "book_content"
    SAMPLE_PAGE = "sample_page"
    SAMPLE_CONTENT = "sample_content"
    # Known, and not about one book.
    OTHER = "other"
    # Known, but its books can't be read from it with certainty.
    BAD = "bad"
    UNKNOWN = "unknown"


class BookId:
    """Amazon's ten-character ID of one edition (ASIN)."""

    _FORM = re.compile(r"[A-Z0-9]{10}")

    @classmethod
    def is_id(cls, text: str | None) -> bool:
        return text is not None and cls._FORM.fullmatch(text) is not None


@dataclass(frozen=True)
class Query:
    """A query string's book IDs. `readable` is False when a name that
    could mean a book's ID is spelled unusually, repeated or has a value
    that isn't exactly an ID."""

    ids: tuple[str, ...]
    readable: bool
    is_sample: bool

    _ID_NAMES = ("asin", "sampleAsin")
    _SAMPLE_PAIR = "contentType=Sample"

    @classmethod
    def parse(cls, text: str) -> Query:
        # Amazon accepts ";" as a separator too (K22).
        pairs = [pair for pair in re.split("[&;]", text) if pair]
        named = [pair.partition("=") for pair in pairs if cls._could_name_a_book(pair)]
        names = [name for name, _, _ in named]
        values = tuple(value for _, _, value in named)
        readable = (
            all(name in cls._ID_NAMES for name in names)
            and len(set(names)) == len(names)
            and all(BookId.is_id(value) for value in values)
        )
        return cls(values if readable else (), readable, cls._SAMPLE_PAIR in pairs)

    @classmethod
    def _could_name_a_book(cls, pair: str) -> bool:
        """Its name holds "asin", or it hides "asin=" in its value, however
        often either was encoded."""
        text = cls._fully_decoded(pair)
        return "asin" in text.partition("=")[0] or "asin=" in text

    @staticmethod
    def _fully_decoded(text: str) -> str:
        decoded = unquote_plus(text).lower()
        while decoded != text:
            text, decoded = decoded, unquote_plus(decoded).lower()
        return decoded


class KnownPaths:
    """The table: exact, case-sensitive paths by method."""

    _ROOT = "/"
    _BOOK_CONTENT = frozenset({
        ("GET", "/renderer/render"),
        ("GET", "/renderer/wordCount"),
        # Asked first for a sample in the account's library (capture K63).
        ("GET", "/service/mobile/reader/startReading"),
        ("GET", "/service/mobile/reader/getAnnotations"),
        ("GET", "/service/mobile/reader/getSearchIndex"),
        ("GET", "/service/web/content/getSearchIndex"),
    })
    _SAMPLE_CONTENT = frozenset({
        ("GET", "/sample/karamel-token"),
        ("POST", "/sample/reftag"),
    })
    # A GET of one of these followed by a book's ID.
    # The second is the library's own page of a sample (capture K64).
    _SAMPLE_PAGE_PREFIXES = ("/sample/", "/kindle-library/sample/")
    _SAMPLE_CONTENT_PREFIXES = (
        "/sample/meta/", "/sample/meta/with-fallback/", "/sample/kcmsMetadata/", "/sample/rec/",
    )
    _OTHER = frozenset({
        ("GET", "/landing"),
        ("GET", "/kindle-library"),
        ("GET", "/kindle-library/benefits"),
        # Titles only, which the library shows anyway (O5).
        ("GET", "/kindle-library/search"),
        ("GET", "/kindle-library/logout"),
        ("GET", "/kindle-library/mobile-not-available"),
        ("POST", "/kindle-library/metrics"),
        ("GET", "/reader/api/csrf/getToken"),
        ("GET", "/reader/api/art/registered-weblabs"),
        ("POST", "/reader/api/art/record-trigger"),
        ("POST", "/reader/uploadMetrics"),
        # Name their book only in the body; they carry no book content (K5).
        ("POST", "/reader/reader-session/can-start-reading"),
        ("POST", "/reader/reader-session/still"),
        ("POST", "/reader/reader-session/done"),
        ("POST", "/sample/trigger-weblab"),
        ("GET", "/rd/uedata"),
        ("GET", "/favicon.ico"),
    })
    # The reader's own code and pictures.
    _STATIC = re.compile(r"/assets/images/[0-9a-f]+\.svg|/static/js/[0-9]+-[0-9a-f]+\.chunk\.js")

    @classmethod
    def find(cls, method: str, path: str) -> tuple[RequestKind, str | None]:
        """The kind of a request, and the ID in its path if it has one."""
        if (method, path) in cls._BOOK_CONTENT:
            return RequestKind.BOOK_CONTENT, None
        if (method, path) in cls._SAMPLE_CONTENT:
            return RequestKind.SAMPLE_CONTENT, None
        if (method, path) in cls._OTHER:
            return RequestKind.OTHER, None
        if method != "GET":
            return RequestKind.UNKNOWN, None

        if path == cls._ROOT:
            return RequestKind.READER_PAGE, None
        if cls._STATIC.fullmatch(path):
            return RequestKind.OTHER, None

        prefix, slash, last = path.rpartition("/")
        if BookId.is_id(last):
            if prefix + slash in cls._SAMPLE_PAGE_PREFIXES:
                return RequestKind.SAMPLE_PAGE, last
            if prefix + slash in cls._SAMPLE_CONTENT_PREFIXES:
                return RequestKind.SAMPLE_CONTENT, last

        return RequestKind.UNKNOWN, None


@dataclass(frozen=True)
class KindleRequest:
    """One request: its kind, every book it names, and its path without
    the query string, which a log row may carry."""

    kind: RequestKind
    books: tuple[str, ...]
    path: str

    # A row for a request nobody recognised keeps this much of its path.
    _UNRECOGNISED_PATH_LENGTH = 120
    # What follows one could be a query string.
    _ENCODED_QUESTION_MARK = re.compile("%3f", re.IGNORECASE)
    _PRINTABLE = re.compile(r"[!-~]+")
    _NEEDS_A_BOOK = frozenset({
        RequestKind.BOOK_CONTENT, RequestKind.SAMPLE_PAGE, RequestKind.SAMPLE_CONTENT,
    })

    @classmethod
    def unreadable(cls) -> KindleRequest:
        return cls._unrecognised(RequestKind.BAD, "/")

    @classmethod
    def parse(cls, method: str, target: str) -> KindleRequest:
        """`target`: the path and query, not decoded."""
        path, _, query_text = target.partition("?")
        if not cls._PRINTABLE.fullmatch(target) or "#" in target:
            return cls._unrecognised(RequestKind.BAD, path)

        kind, path_id = KnownPaths.find(method, path)
        if kind is RequestKind.UNKNOWN:
            return cls._unrecognised(kind, path)

        query = Query.parse(query_text)
        books = tuple(dict.fromkeys(((path_id,) if path_id else ()) + query.ids))
        if not query.readable or (kind in cls._NEEDS_A_BOOK and not books):
            return cls._unrecognised(RequestKind.BAD, path)

        return cls(cls._refined(kind, books, query), books, path)

    @staticmethod
    def _refined(kind: RequestKind, books: tuple[str, ...], query: Query) -> RequestKind:
        if kind is RequestKind.READER_PAGE and not books:
            return RequestKind.OTHER
        if kind is RequestKind.BOOK_CONTENT and query.is_sample:
            return RequestKind.SAMPLE_CONTENT
        return kind

    @classmethod
    def _unrecognised(cls, kind: RequestKind, path: str) -> KindleRequest:
        return cls(kind, (), cls._ENCODED_QUESTION_MARK.split(path)[0][:cls._UNRECOGNISED_PATH_LENGTH])
