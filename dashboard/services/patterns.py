"""Domain patterns: how a typed domain, a pasted URL or a stored regex is
parsed, compared and shown (the internal planning notes §2c, 14 §2b). The parsing rules
moved here verbatim from dashboard.py, which keeps the old names as
aliases; every domain form (Domains, Always Allow, Categories) uses them so
they can't diverge."""
from __future__ import annotations

import re
from urllib.parse import urlparse

import matching
from services.result import ServiceError


def pattern_json(pattern: str | None) -> dict:
    """The raw pattern plus the admin-facing wildcard form (the legacy
    pattern_display filter and wildcard_pattern test), computed once,
    server-side."""
    pattern = pattern or ""
    wildcard = matching.pattern_to_wildcard(pattern)
    return {"pattern": pattern, "pattern_display": wildcard or pattern, "is_regex": wildcard is None}


def _like_contains(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def pattern_search_sql(column: str, q: str) -> tuple[str, list[str]]:
    """A SQL condition (and its parameters) for "the text an admin typed
    appears in this stored pattern", for a search done in SQL.

    The Pattern column shows pattern_display, not the stored text:
    `poker-site.example` is stored as `poker\\-site\\.example` (re.escape():
    pasted, synced and seeded rows) or `poker-site\\.example` (the add
    form), and `*.example.com` as `[a-z0-9_-]*\\.example\\.com`. A plain
    LIKE on the stored text found nothing for a search holding a dot, a
    hyphen or a `*` (internal #196). So the stored text is compared in the shown
    form: label wildcards back to `*`, backslashes dropped, which is what
    matching.pattern_to_wildcard() shows. The stored text is searched as
    well, for a hand-written regex (shown as stored).

    Letters and digits are stored as typed, so a search made only of those
    keeps the plain LIKE: rewriting each row costs about three times as much
    over a 900,000-row list."""
    raw = f"{column} LIKE ? ESCAPE '\\'"
    if q.isalnum():
        return raw, [_like_contains(q)]
    shown, shown_q = column, q
    # Only a search holding a `*` can match across a label wildcard, so
    # only that one pays for turning them back.
    for token in matching._LABEL_WILDCARDS if "*" in q else ():
        shown =f"replace({shown}, '{token}', '*')"
        shown_q = shown_q.replace(token, "*")
    shown = f"replace({shown}, '\\', '')"
    shown_q = shown_q.replace("\\", "")
    return f"({raw} OR {shown} LIKE ? ESCAPE '\\')", [_like_contains(q), _like_contains(shown_q)]


def _shown_text(text: str) -> str:
    for token in matching._LABEL_WILDCARDS:
        text = text.replace(token, "*")
    return text.replace("\\", "")


def pattern_matches_search(pattern: str | None, q: str) -> bool:
    """pattern_search_sql()'s rule for a list filtered in Python (the
    Domains page): `q` appears in the pattern as shown or as stored."""
    pattern, q = (pattern or "").lower(), q.lower()
    return q in pattern or _shown_text(q) in _shown_text(pattern)


URL_LIKE_PATTERN_RE = re.compile(r"://|[/\s]")

# Query parameters that only track where a link came from; dropped before a
# pasted URL's query is kept in a page rule (internal #73).
TRACKING_QUERY_KEYS = frozenset({"ref", "fbclid", "gclid", "si", "feature", "source", "igshid"})


def looks_like_a_pasted_url(pattern: str) -> bool:
    """A domain-matching regex (common/matching.py's `_domain_regex`) is
    anchored against a bare hostname and never legitimately needs a scheme,
    a path separator or whitespace. `re.compile()` alone accepts
    `https://example.com/page`, which can never match once anchored -- a
    household domain was stored that way for days before anyone noticed.
    Only for forms that take a hand-typed pattern; callers that extract a
    hostname from a URL themselves don't need it."""
    return bool(URL_LIKE_PATTERN_RE.search(pattern))


def parse_domain_pattern(raw: str, is_regex: bool) -> str:
    """The stored pattern for a typed domain, or ServiceError(field="pattern").
    Wildcards by default (`*.example.com`, internal #26: matching.
    wildcard_to_pattern()); the raw regex only when "Regular expression
    (advanced)" (`is_regex`) is ticked."""
    raw = (raw or "").strip()
    if not raw:
        raise ServiceError("patterns.required", "Pattern is required.", field="pattern")
    if len(raw) > 200:
        raise ServiceError("patterns.too_long", "Pattern too long (200 characters max).", field="pattern")
    if looks_like_a_pasted_url(raw):
        raise ServiceError(
            "patterns.looks_like_url",
            "That looks like a URL, not a domain -- paste just the hostname (e.g. example.com), no scheme or path.",
            field="pattern",
        )
    if is_regex:
        # Checked the way it's used (internal #111): every consumer wraps the
        # pattern with domain_suffix_regex_body() before compiling (Squid
        # helpers, HAProxy PCRE2, AdGuard RE2), so e.g. `(?i)site\.com`
        # compiled alone but failed wrapped and silently never matched in
        # Squid. Features RE2 lacks (AdGuard drops the rule, which fails
        # open) are refused too.
        try:
            re.compile(matching.domain_suffix_regex_body(raw))
        except re.error as exc:
            raise ServiceError("patterns.bad_regex", f"Not a valid regex: {exc}",
                               params={"detail": str(exc)}, field="pattern") from exc
        if re.search(r"\(\?<?[=!]|\(\?P=|\\[1-9]", raw):
            raise ServiceError(
                "patterns.regex_unsupported",
                "That regex uses a feature AdGuard's regex engine doesn't support "
                "(lookahead/lookbehind or a backreference).",
                field="pattern",
            )
        return raw
    try:
        return matching.wildcard_to_pattern(raw)
    except matching.WildcardPatternError as exc:
        raise ServiceError("patterns.bad_wildcard", str(exc), params={"detail": str(exc)}, field="pattern") from exc


def find_duplicate_pattern(existing_patterns: list[str], pattern: str) -> str | None:
    """Whichever existing pattern means the same domain as `pattern` once
    escaping differences are normalized away, or None. A UNIQUE constraint
    only catches an exact string match: `app-measurement\\.com` and
    `app\\-measurement\\.com` were both added once (2026-09-18)."""
    normalized = matching.normalize_domain_pattern(pattern)
    for existing in existing_patterns:
        if matching.normalize_domain_pattern(existing) == normalized:
            return existing
    return None


def pattern_for_host(host: str) -> str:
    """The stored pattern for one exact host name, in the same form the
    domain forms store it, so the two never differ."""
    try:
        return matching.wildcard_to_pattern(host)
    except matching.WildcardPatternError:
        return re.escape(host)


def path_to_pattern(path: str) -> str:
    """A starting-point regex for a real request path: query stripped,
    anchored at the start, regex-escaped, no trailing anchor -- so it also
    matches anything after it (internal #6: one comic's URL keeps matching its
    later chapters). Bare root is the exception: `^/` would match every
    path on the site, so "/" becomes `^/$` (found 2026-09-19 approving a
    homepage)."""
    path = (path or "/").split("?", 1)[0]
    if path == "/":
        return r"^/$"
    return "^" + re.escape(path)


def extract_path(raw: str) -> str:
    """A bare path (`/comics/foo`) or a full URL (scheme optional) -> just
    the path, always with a leading slash."""
    raw = raw.strip()
    if "://" not in raw and not raw.startswith("/"):
        # "example.com/x" would otherwise parse as an all-path relative URL.
        raw = "https://" + raw
    return urlparse(raw).path or "/"


def extract_domain(raw: str) -> str | None:
    """One pasted line -- a bare domain, a domain with a path or a full URL
    -> the lowercased hostname without a leading "www.", or None if there's
    nothing usable (blank or a # comment line)."""
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    if "://" not in raw:
        raw = "https://" + raw
    host = urlparse(raw).hostname
    if not host:
        return None
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None
