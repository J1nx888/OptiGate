#!/usr/bin/env python3
"""Parses a fetched category blocklist's text into plain domain names.
Pure function, no network access (see common/category_fetch.py for
the fetch side). Handles the four formats documented on
`parse_hostlist()` below, covering the real-world list sources this
project pulls from (e.g. https://github.com/blocklistproject/Lists).

Returns PLAIN, lowercased domain strings -- NOT regex-escaped. Callers
that store a result into `category_domains.pattern` (matched later via
common/matching.py's `_domain_regex()`-style suffix anchoring, same as
`domains.pattern`) are responsible for `re.escape()`-ing each one first,
same as `defaults/seed_defaults.py` hand-escapes its own seeded patterns
(e.g. `"google\\.com"`) -- kept as a separate step rather than done here,
so this module stays about text extraction only.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

_COMMENT_PREFIXES = ("#", "!")

# Hosts-file style: "<ip> <hostname> [alias...]". Recognizes the null-route
# IPs real blocklists actually use (BlockListProject's own `hosts`-format
# files use 0.0.0.0; the IPv6 forms are included defensively for other
# hosts-style sources that use them).
_HOSTS_IP_PREFIXES = ("0.0.0.0", "127.0.0.1", "::", "::1")

# AdGuard/uBlock style: "||hostname^" optionally followed by more modifiers
# (e.g. "||hostname^$important") -- matches BlockListProject's own
# `adguard/*-ags.txt` files, which use exactly this shape with no other
# rule forms mixed in.
_ADGUARD_RULE_RE = re.compile(r"^\|\|([^\^$]+)\^?")

# A full URL per line -- e.g. "http://example.com" or
# "http://example.com?p=tgraph&r=home_home" (some real lists in this shape
# glue a query string straight onto the bare hostname with no `/` in
# between, which urlparse() still handles correctly). Only the scheme is
# checked here; urlparse() does the actual host extraction.
_URL_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)

# A bare domain-per-line entry: letters/digits/hyphens, dot-separated
# labels. Deliberately conservative -- a line that doesn't look like a
# plausible hostname is skipped rather than guessed at.
_BARE_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")

# v2fly/domain-list-community style (github.com/v2fly/domain-list-community).
# Lines there can carry one or more trailing " @attribute" tags (region /
# purpose markers, e.g. "ggpht.cn @cn", "ads.youtube.com @ads",
# "example.com @ads @cn") and an optional leading "domain:" or "full:"
# match-type prefix ("full:example.com" is exact-match-only, "domain:" is the
# implicit default). _unwrapped() strips both so the plain hostname underneath
# is picked up by the bare-domain / hosts / URL handling below. The format's other line
# kinds -- "keyword:", "regexp:", "include:" -- are deliberately left alone:
# they are not plain domains and stay skipped by _normalize() exactly as
# before (a "keyword:" line must never be emitted as if it were a hostname).
_V2FLY_DOMAIN_PREFIX_RE = re.compile(r"^(?:domain|full):", re.IGNORECASE)


# A hosts file's own header lines ("127.0.0.1 localhost.localdomain",
# "0.0.0.0 0.0.0.0") are not sites: a name whose last label is a number
# is an address, and these last labels name this machine (internal #463).
_LOOPBACK_LABELS = frozenset({"localhost", "localdomain"})


def _normalize(hostname: str) -> str | None:
    hostname = hostname.strip().rstrip(".").lower()
    if not hostname or not _BARE_DOMAIN_RE.match(hostname):
        return None
    last_label = hostname.rsplit(".", 1)[-1]
    if last_label.isdigit() or last_label in _LOOPBACK_LABELS:
        return None
    return hostname


def _unwrapped(line: str) -> str:
    """A line without its v2fly attribute tags and match-type prefix, its
    words one space apart. Works word by word: a regex over the spaces took
    hours on one long line, with the controller stopped (internal #823)."""
    words = line.split()
    while len(words) > 1 and words[-1].startswith("@") and words[-1] != "@":
        words.pop()

    return _V2FLY_DOMAIN_PREFIX_RE.sub("", " ".join(words), count=1)


def parse_hostlist(text: str) -> list[str]:
    """Parses `text` (a whole fetched list) into a deduplicated list of
    plain domain names, preserving first-seen order. Supports, per line:

      - a full-line comment (`#` or `!` as the first non-whitespace
        character) or a blank line -- skipped.
      - AdGuard/uBlock style: `||example.com^`, with or without trailing
        modifiers (`$important`, etc. -- ignored).
      - hosts-file style: `0.0.0.0 example.com` (and the other
        _HOSTS_IP_PREFIXES) -- every whitespace-separated token after the
        IP is treated as a hostname (some hosts files list aliases on one
        line).
      - a full URL, e.g. `http://example.com` or
        `https://example.com/some/path?query=1` -- the hostname is
        extracted via `urlparse()`. Needed because a list formatted this
        way (one full URL per line) produces zero domains under the
        other three formats above, none of which recognize a URL with a
        scheme.
      - a bare domain on its own line.
      - v2fly/domain-list-community style: a bare domain (or a `domain:` /
        `full:` prefixed one) with zero or more trailing ` @attribute` tags,
        e.g. `ggpht.cn @cn`, `full:ads.youtube.com @ads`. The prefix and the
        tags are stripped; the hostname underneath is then parsed as a bare
        domain. `keyword:` / `regexp:` / `include:` lines from that same
        format are NOT unwrapped -- they are not plain domains and stay
        skipped.

    A line matching none of these shapes (malformed, or a rule type this
    parser doesn't understand -- e.g. a regex rule, an exception rule
    starting `@@`) is silently skipped, not raised on -- a category sync is
    a best-effort refresh of a large third-party file; one weird line
    should never abort the whole sync. Skipped-line volume isn't currently
    surfaced anywhere; if a real subscription source turns out to need
    more format coverage than this, that'll show up as a suspiciously
    small resulting category_domains count, worth keeping in mind if a
    future format needs adding here.
    """
    seen: dict[str, None] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(_COMMENT_PREFIXES):
            continue

        # Before the format dispatch, so a tagged hosts/AdGuard/URL line is
        # unwrapped too; harmless for those formats, which never legitimately
        # carry a space-separated trailing "@" token.
        line = _unwrapped(line)
        if not line:
            continue

        match = _ADGUARD_RULE_RE.match(line)
        if match:
            domain = _normalize(match.group(1))
            if domain:
                seen.setdefault(domain, None)
            continue

        parts = line.split()
        if len(parts) >= 2 and parts[0] in _HOSTS_IP_PREFIXES:
            for token in parts[1:]:
                domain = _normalize(token)
                if domain:
                    seen.setdefault(domain, None)
            continue

        if _URL_SCHEME_RE.match(line):
            try:
                hostname = urlparse(line).hostname
            except ValueError:
                hostname = None
            domain = _normalize(hostname) if hostname else None
            if domain:
                seen.setdefault(domain, None)
            continue

        if len(parts) == 1:
            domain = _normalize(parts[0])
            if domain:
                seen.setdefault(domain, None)

    return list(seen.keys())
