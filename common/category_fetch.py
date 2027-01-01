#!/usr/bin/env python3
"""Fetches each `categories` row's `subscription_url` and refreshes its
`category_domains` rows.

Lives in common/ (not controller/), deliberately -- both the dashboard's
"Sync now" buttons (dashboard/services/categories.py: on-demand calls, no
background loop) AND the controller's scheduled `run_loop()` below
(started by controller/background_tasks.py) need this, and the two are separate container images
that each flat-copy common/*.py alongside their own directory's *.py
into ONE shared /app/ (see controller/Dockerfile's own comment on this
layout) -- a same-named file in both common/ and controller/ would
silently collide (whichever COPY ran last would win in each image).

Own tiny urllib client (`_OPENER`/`_fetch()`), the same shape as
cr_api.py's and yt_api.py's, with its own error type: it fetches
arbitrary third-party blocklist files.
"""
from __future__ import annotations

import hashlib
import logging
import http.client
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import db
from blocklist_parser import parse_hostlist
from fetch_target import FetchTarget, PublicConnector
from category_list_store import CategoryListStore
from periodic import PeriodicTask, RunNowRequest
from timed_download import TimedHTTPHandler, TimedHTTPSHandler

log = logging.getLogger("category_fetch")

DEFAULT_TIMEOUT = 20.0
# Real category lists run large (the biggest is on the order of a
# million domains / tens of MB as plain text) -- this cap is about
# refusing a runaway/unexpected response, not about the normal case.
MAX_RESPONSE_BYTES = 64 * 1024 * 1024

# Asks run_loop() for a full pass at its next check (request_sync()), and
# the request the last finished full pass answered (answer_request()). A
# backup restore asks, since it empties every downloaded list (internal #356);
# Health reads both to say the lists are downloading.
RUN_NOW_SETTING = "category_fetch_run_now_requested_at"
ANSWERED_SETTING = "category_fetch_run_now_answered"
# How often run_loop() checks whether a pass is due.
TICK_SECONDS = 60.0
# The first wait before the lists that failed are tried again (FetchSchedule).
RETRY_SECONDS = 900.0



class _PublicOnlyRedirects(HTTPRedirectHandler):
    """Follows a redirect only to a public http(s) target. The private-host
    check used to cover just the stored URL, so a list host answering 302
    to the router's admin page or a local service was followed by the
    controller's unattended sync every cycle (internal #102)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not FetchTarget(newurl).is_public():
            raise HTTPError(newurl, code, f"refusing redirect to a private or non-http target: {newurl}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_CONNECT = PublicConnector().connect
_OPENER = build_opener(
    ProxyHandler({}), _PublicOnlyRedirects(), TimedHTTPHandler(_CONNECT), TimedHTTPSHandler(_CONNECT))


class CategoryFetchError(RuntimeError):
    """Raised for any failure fetching or applying a category's
    subscription_url -- unreachable host, non-2xx response, or the size
    cap exceeded. Callers (run_loop below) must treat this the same way
    every controller loop treats its own error: log it and retry
    next cycle, never crash the process over one bad or slow-to-update
    third-party list."""


def _fetch(url: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    # Every fetch, not just a saved URL: a restored address and an
    # include line reach here unchecked otherwise (internal #463).
    if not FetchTarget(url).is_public():
        raise CategoryFetchError(f"refusing to fetch a private or non-http address: {url}")
    request = Request(url, headers={"User-Agent": "optigate-category-fetch/1.0"})
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise CategoryFetchError(f"HTTP {exc.code} fetching {url}") from exc
    except URLError as exc:
        raise CategoryFetchError(f"could not reach {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise CategoryFetchError(f"request to {url} timed out: {exc}") from exc
    # A connection reset or TLS error mid-read (internal #101), or a host name that can't be encoded (ValueError).
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise CategoryFetchError(f"reading {url} failed: {exc}") from exc
    if len(data) > MAX_RESPONSE_BYTES:
        raise CategoryFetchError(
            f"{url} exceeded the {MAX_RESPONSE_BYTES}-byte cap -- refusing a possibly-truncated "
            "or unexpectedly huge response"
        )
    return data.decode("utf-8", errors="replace")


# v2fly/domain-list-community's own "include:<name>" convention (see
# common/blocklist_parser.py's own docstring for the sibling domain:/
# full:/@attribute conventions this shares) -- a line that names another
# file in the SAME directory to pull in wholesale, rather than a domain
# of its own. That project's own "category" files (e.g.
# data/category-games, data/category-entertainment) are entirely made
# of these -- zero literal domains -- so fetching one directly and
# handing it straight to parse_hostlist() would silently produce zero
# domains. Deliberately matched generically (not gated on the URL being
# v2fly-specific) since parse_hostlist() already silently ignores an
# include: line either way -- this is a no-op, zero-extra-fetch case
# for any source that never uses the convention.
_INCLUDE_LINE_RE = re.compile(r"^include:(\S+)((?:\s+@\S+)*)\s*$", re.IGNORECASE)
_ATTRIBUTE_RE = re.compile(r"\s@(\S+)")


class IncludeFilter:
    """The `@attr` / `@-attr` tags on an include line: take only the
    included file's lines that carry every `@attr` and none of the
    `@-attr` ones. `include:google @cn` pulls in google's China entries,
    not all of google (internal #463)."""

    def __init__(self, tags: str) -> None:
        names = _ATTRIBUTE_RE.findall(f" {tags}")
        self._wanted = frozenset(name for name in names if not name.startswith("-"))
        self._refused = frozenset(name[1:] for name in names if name.startswith("-"))

    def apply(self, text: str) -> str:
        if not self._wanted and not self._refused:
            return text
        return "\n".join(line for line in text.splitlines() if self._keeps(line))

    def _keeps(self, line: str) -> bool:
        tags = frozenset(_ATTRIBUTE_RE.findall(f" {line.strip()}"))
        return self._wanted <= tags and not self._refused & tags


# Refuses to chase an unbounded/malicious include chain -- a category's
# subscription_url is admin-supplied and fetched automatically by an
# unattended background job with no further checks (same SSRF-adjacent
# trust boundary dashboard/services/categories.py's validate_subscription_url() already
# documents), so an include graph needs the same "don't trust it to be
# well-behaved" discipline as the response-size cap above. 300
# comfortably covers every real category in v2fly's own catalog (the
# largest, category-entertainment, resolves to roughly 150 files) with
# headroom, while still refusing a pathological/hostile one.
MAX_INCLUDED_FILES = 300

# Bounds total accumulated text across the WHOLE include chain, not just
# each individual fetch (MAX_RESPONSE_BYTES) or the file count
# (MAX_INCLUDED_FILES): those two caps alone still allow up to
# MAX_INCLUDED_FILES * MAX_RESPONSE_BYTES (300 * 64 MiB) of Python
# strings to accumulate in `merged` before parse_hostlist() ever runs,
# risking an OOM kill of the container mid-sync. 256 MiB is generous
# relative to any real category (the biggest is tens of MB per this
# module's own docstring) while staying well short of that worst case.
MAX_TOTAL_INCLUDE_BYTES = 256 * 1024 * 1024


# How long one list's includes may take together; each file has its own limit as well (common/timed_download.py).
MAX_INCLUDE_SECONDS = 600.0


class _IncludeChain:
    """One list's `include:<name>` lines, followed through every file they name in the list's directory, so
    parse_hostlist() sees every domain a v2fly-style category file resolves to, often none of them its own.

    Each file is read once, which also ends a cycle. An unreadable include is skipped: a partial category is
    better than none at all. What is missing is added to `failed`, a file past one of the limits too, so a
    caller replacing a working list can keep it instead (internal #463, #823)."""

    def __init__(self, url: str, timeout: float, failed: list[str], clock: Callable[[], float] = time.monotonic) -> None:
        self._timeout = timeout
        self._failed = failed
        self._clock = clock
        self._ends_at = clock() + MAX_INCLUDE_SECONDS
        self._visited = {url}
        self._size = 0
        self._stopped = False

    def merged(self, url: str, text: str) -> str:
        """`text`, read from `url`, with everything it includes after it."""
        self._size += len(text)
        base_dir = url.rsplit("/", 1)[0]
        parts = [text]
        for raw_line in text.splitlines():
            match = _INCLUDE_LINE_RE.match(raw_line.strip())
            if not match:
                continue

            name, include_filter = match.group(1), IncludeFilter(match.group(2))
            sibling_url = f"{base_dir}/{name}"
            if sibling_url in self._visited:
                continue
            if self._stops_at(name, url):
                break

            self._visited.add(sibling_url)
            try:
                sibling_text = _fetch(sibling_url, timeout=self._timeout)
            except CategoryFetchError as exc:
                log.warning("skipping unreachable include %r from %s: %s", name, url, exc)
                self._failed.append(name)
                continue
            parts.append(include_filter.apply(self.merged(sibling_url, sibling_text)))
        return "\n".join(parts)

    def _stops_at(self, name: str, url: str) -> bool:
        """Whether a limit ends the chain before `name`; the first file left out is reported."""
        if self._stopped:
            return True

        limit = self._limit_reached()
        if limit is None:
            return False

        self._stopped = True
        log.warning("includes of %s stop at %r: %s", url, name, limit)
        self._failed.append(f"{name}: {limit}")
        return True

    def _limit_reached(self) -> str | None:
        if len(self._visited) >= MAX_INCLUDED_FILES:
            return f"more than {MAX_INCLUDED_FILES} files"
        if self._size >= MAX_TOTAL_INCLUDE_BYTES:
            return f"more than {MAX_TOTAL_INCLUDE_BYTES} bytes"
        if self._clock() >= self._ends_at:
            return f"more than {MAX_INCLUDE_SECONDS:.0f} seconds"
        return None


def _resolve_includes(base_url: str, text: str, timeout: float, failed: list[str] | None = None) -> str:
    return _IncludeChain(base_url, timeout, failed if failed is not None else []).merged(base_url, text)


def fetch_and_sync_category(conn: sqlite3.Connection, category: sqlite3.Row, timeout: float = DEFAULT_TIMEOUT) -> int:
    """Fetches `category['subscription_url']`, parses it, and replaces
    that category's `source='subscription'` rows with the result --
    `source='manual'` rows are never touched (see common/db.py's
    category_domains comment). Each fetched domain is stored
    `re.escape()`d (see common/blocklist_parser.py's own docstring on why
    that's this caller's job, not the parser's). Returns the number of
    domains fetched. Raises CategoryFetchError if `subscription_url` is
    unset -- callers (run_loop below) should only ever call this for a
    category that has one.

    **Skips the write when nothing changed**: the
    fetched, parsed domain set is hashed (sorted + deduplicated first,
    so a source that just reordered its lines doesn't look "changed")
    and compared against `categories.last_subscription_hash` from the
    PREVIOUS sync. Only a real difference triggers the rewrite -- see
    `category_domains`' own schema comment for why an always-rewrite
    approach is expensive at real scale (a large subscription category
    can run into the hundreds of thousands of domains). `last_synced_at`
    is still advanced either way: a no-op cycle still successfully
    checked, it just found nothing to apply, and the dashboard's
    staleness display should reflect that this category is actively
    being kept up to date, not that the sync job silently stopped
    running.
    """
    url = category["subscription_url"]
    if not url:
        raise CategoryFetchError(f"category {category['name']!r} has no subscription_url set")

    text = _fetch(url, timeout=timeout)
    failed: list[str] = []
    text = _resolve_includes(url, text, timeout=timeout, failed=failed)
    domains = parse_hostlist(text)

    # Sorted + deduplicated -- exactly the set INSERT OR IGNORE ends up
    # storing anyway (category_domains has a UNIQUE(category_id,
    # pattern) constraint), computed once here and reused for both the
    # hash and (below) the actual insert, instead of calling re.escape()
    # a second time per domain.
    patterns = sorted({re.escape(domain) for domain in domains})
    content_hash = hashlib.sha256("\n".join(patterns).encode("utf-8")).hexdigest()

    now = db.now_iso()
    # The hash alone isn't proof the rows are there: backup restore and a
    # subscription-URL change both delete this category's subscription
    # rows but keep last_subscription_hash, so an identical list was
    # skipped forever and the category stayed empty (internal #52).
    has_subscription_rows = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM category_domains WHERE category_id = ? AND source = 'subscription')",
        (category["id"],),
    ).fetchone()[0]
    # An empty answer (an error page served as 200) or a list missing
    # includes would replace a working list: it keeps its last download,
    # as a failed fetch does (internal #463). A category with nothing yet takes
    # what there is.
    if has_subscription_rows and failed:
        raise CategoryFetchError(
            f"{len(failed)} file(s) {url} includes couldn't be read ({', '.join(failed[:3])}); "
            "the last download stays in force"
        )
    if has_subscription_rows and not patterns:
        raise CategoryFetchError(f"{url} returned no domains; the last download stays in force")
    if content_hash == category["last_subscription_hash"] and (has_subscription_rows or not patterns):
        conn.execute("UPDATE categories SET last_synced_at = ? WHERE id = ?", (now, category["id"]))
        conn.commit()
        return len(domains)

    # Only the difference is written, in short transactions, with the
    # hash last (internal #166): see CategoryListStore.
    CategoryListStore(conn).replace_subscription(category["id"], patterns, content_hash, now)
    return len(domains)


@dataclass
class SyncResult:
    """One pass over the subscription categories: the domain count of each
    one synced, and why each failed one failed, by category id."""

    synced: dict[str, int] = field(default_factory=dict)
    failed: dict[int, tuple[str, str]] = field(default_factory=dict)

    def failure_message(self) -> str:
        """The failed lists in one line, for Events (internal #356)."""
        details = "; ".join(f"{name} ({reason})" for name, reason in self.failed.values())
        return f"{len(self.failed)} category {'list' if len(self.failed) == 1 else 'lists'} " \
               f"could not be downloaded: {details}"


def sync_categories(conn: sqlite3.Connection, ids: set[int] | None = None,
                    timeout: float = DEFAULT_TIMEOUT) -> SyncResult:
    """Refreshes every category that has a subscription_url, or only those
    of them in `ids`. One category's failure, expected (an unreachable
    host) or not, is recorded and skipped and never ends the pass (internal #823).
    A database error does: it isn't the list's, and the whole pass is tried again."""
    result = SyncResult()
    categories = conn.execute(
        "SELECT * FROM categories WHERE subscription_url IS NOT NULL AND subscription_url != '' ORDER BY name"
    ).fetchall()
    for category in categories:
        if ids is not None and category["id"] not in ids:
            continue
        try:
            result.synced[category["name"]] = fetch_and_sync_category(conn, category, timeout=timeout)
        except CategoryFetchError as exc:
            log.warning("category sync failed for %r: %s", category["name"], exc)
            result.failed[category["id"]] = (category["name"], str(exc))
        except sqlite3.Error:
            raise
        except Exception as exc:
            log.exception("category sync failed for %r", category["name"])
            result.failed[category["id"]] = (category["name"], f"unexpected error: {exc!r}")
    return result


def request_sync(conn: sqlite3.Connection) -> None:
    """Asks the controller to download every subscription category within
    about a minute (TICK_SECONDS). Doesn't commit. A backup restore asks
    this: it empties every downloaded list (internal #356)."""
    db.set_setting(conn, RUN_NOW_SETTING, db.now_iso())


def sync_pending(conn: sqlite3.Connection) -> str | None:
    """When the request_sync() no full pass has answered yet was made, or
    None."""
    requested = db.get_setting(conn, RUN_NOW_SETTING, "") or ""
    if not requested or requested == (db.get_setting(conn, ANSWERED_SETTING, "") or ""):
        return None
    return requested


def answer_request(conn: sqlite3.Connection, requested: str) -> None:
    """Records that a full pass which started after `requested` (the
    RUN_NOW_SETTING value read before it began) has finished, failed
    lists or not: Health then stops saying the lists are downloading.
    Commits."""
    if requested:
        db.set_setting(conn, ANSWERED_SETTING, requested)
        conn.commit()


class FetchSchedule:
    """When the lists are downloaded: at the first check, then once
    `interval` seconds have passed since the last full pass, and at the
    next check after each new request_sync() (a RUN_NOW_SETTING value not
    yet seen). After a pass where some lists failed, only those are tried
    again, RETRY_SECONDS later, doubling after each failed retry up to
    `interval`: a list that was emptied by a restore and failed comes back
    soon, and one that stays broken doesn't fill Events."""

    ALL = "all"
    FAILED = "failed"

    def __init__(self, interval: float, seen_request: str, clock: Callable[[], float] = time.monotonic,
                 retry_seconds: float = RETRY_SECONDS) -> None:
        if interval <= 0:
            raise ValueError(f"the category fetch interval must be positive, got {interval}")
        self._interval = interval
        self._seen_request = seen_request
        self._clock = clock
        self._retry_seconds = retry_seconds
        self._last_full: float | None = None
        self.failed_ids: set[int] = set()
        self._retries = 0
        self._retry_at: float | None = None

    def due(self, requested: str) -> str | None:
        """ALL, FAILED (only failed_ids) or None (nothing to do now)."""
        if requested != self._seen_request:
            return self.ALL
        if self._last_full is None or self._clock() - self._last_full >= self._interval:
            return self.ALL
        if self.failed_ids and self._retry_at is not None and self._clock() >= self._retry_at:
            return self.FAILED
        return None

    def finished(self, kind: str, requested: str, failed_ids: set[int]) -> None:
        """Records a finished pass of `kind`, the request it answered and
        the lists that failed in it."""
        if kind == self.ALL:
            self._seen_request = requested
            self._last_full = self._clock()
            self._retries = 0
        else:
            self._retries += 1
        self.failed_ids = set(failed_ids)
        if self.failed_ids:
            delay = min(self._retry_seconds * 2 ** self._retries, self._interval)
            self._retry_at = self._clock() + delay
        else:
            self._retries = 0
            self._retry_at = None

    def crashed(self, kind: str, requested: str) -> None:
        """Records a pass that raised something other than a download
        failure (a locked database): the request counts as seen, and the
        pass is tried again RETRY_SECONDS later, not at every check."""
        if kind == self.ALL:
            self._seen_request = requested
            self._last_full = self._clock() - max(self._interval - self._retry_seconds, 0.0)
        elif self.failed_ids:
            self._retry_at = self._clock() + self._retry_seconds


def run_loop(interval: float, on_error=None, on_success=None):
    """Downloads the subscription categories whenever FetchSchedule says
    so, checked every TICK_SECONDS (or `interval`, if shorter) on its own
    background thread, with its own connection opened on that thread
    (sqlite3.Connection objects are only usable from the thread that
    created them) -- same PeriodicTask shape as
    controller/filter_lists_sync.py's run_loop().

    A pass where any list failed raises CategoryFetchError after trying
    every list, so `on_error` records it in Events (internal #356); `on_success`
    runs after a pass with no failures (and never on a check where nothing
    was due, which would read as a recovery that didn't happen). The
    request already stored is read first, so a restart doesn't take an
    old request for a new one."""
    schedule = FetchSchedule(interval, RunNowRequest.stored(RUN_NOW_SETTING))

    def task(conn: sqlite3.Connection) -> None:
        requested = db.get_setting(conn, RUN_NOW_SETTING, "") or ""
        kind = schedule.due(requested)
        if kind is None:
            return
        try:
            result = sync_categories(conn, None if kind == FetchSchedule.ALL else schedule.failed_ids)
        except Exception:
            schedule.crashed(kind, requested)
            raise
        if kind == FetchSchedule.ALL:
            answer_request(conn, requested)
        schedule.finished(kind, requested, set(result.failed))
        if result.failed:
            raise CategoryFetchError(result.failure_message())
        if on_success is not None:
            on_success()

    return PeriodicTask.with_connection(min(TICK_SECONDS, interval), task, thread_name="category-fetch",
                                        on_error=on_error)
