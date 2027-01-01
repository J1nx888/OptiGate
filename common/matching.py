#!/usr/bin/env python3
"""Pattern matching helpers shared by the Squid helper scripts."""
from __future__ import annotations

import functools
import ipaddress
import json
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import threading

from dns_layout import MAX_NAME_LENGTH


def domain_suffix_regex_body(pattern: str) -> str:
    """The shared anchoring convention every domain-suffix regex in this
    project uses: matches `pattern` itself or any subdomain of it, never
    a mere substring (see _domain_regex()'s own docstring for the
    concrete evilcrunchyroll.com/jsdelivr.net examples this guards
    against). Returns just the raw pattern BODY -- no case-insensitivity
    flag, no compilation -- so each of this project's regex-consuming
    contexts can wrap it in whatever its own engine needs:

    - Python's stdlib `re` (_domain_regex() below, compiled with
      re.IGNORECASE).
    - the OptiGate DNS App's .NET regexes
      (controller/dns_rules.py's Match.for_pattern(), prefixed with the
      `(?i)` inline flag instead of a separate IGNORECASE argument).
    - HAProxy's PCRE2 ACL pattern matching
      (controller/sni_router_sync.py, also `(?i)`-prefixed).

    Ends in a plain `$`, not Python's own `\\Z` -- RE2 has no `\\Z` at
    all, and the two are equivalent for every real caller here anyway
    (a DNS query name or TLS SNI value never contains an embedded
    newline, the one case where `$` and `\\Z` would ever actually
    differ), so `$` is the one ending that's genuinely valid,
    unchanged syntax across all three engines rather than something
    each has to special-case.

    One definition shared across all three, instead of three
    independently-drifting copies of the same anchoring rule.
    """
    return r"(?:^|\.)(?:" + pattern + r")$"


# ----------------------------------------------------------------
# Wildcard domain input (internal #26). Admins type `*.fbcdn.net` or
# `*mqtt*.facebook.com`; the stored pattern stays the same kind of regex
# body every consumer above already understands, so enforcement never
# sees the difference. Raw regex remains available behind the forms'
# "regular expression (advanced)" checkbox.
# ----------------------------------------------------------------

# What `*` becomes: any run of characters within ONE name label. A
# wildcard never needs to span dots, because a pattern already matches
# every subdomain (domain_suffix_regex_body()).
WILDCARD_LABEL_REGEX = "[a-z0-9_-]*"
# Label wildcards read back as `*`: ours, plus the hand-typed form from
# the 2026-09-21 Messenger Kids troubleshooting.
_LABEL_WILDCARDS = (WILDCARD_LABEL_REGEX, "[a-z0-9-]*")
_WILDCARD_INPUT = re.compile(r"^[a-z0-9_*-]+(?:\.[a-z0-9_*-]+)*$")
# Second-level labels country-code registries sell names under (co.uk,
# com.au, ac.jp...): under a two-letter TLD, `*.co.uk` covers a whole
# ending just like `*.com` does. Not the full Public Suffix List -- the
# common shapes, with raw regex mode as the escape hatch for the rest.
_SECOND_LEVEL_SUFFIX_LABELS = frozenset({
    "ac", "co", "com", "edu", "gob", "gov", "go", "gv", "in", "ltd", "me", "mil",
    "ne", "net", "nhs", "nic", "nom", "or", "org", "plc", "sch",
})


SECOND_LEVEL_SUFFIX_LABELS = _SECOND_LEVEL_SUFFIX_LABELS


class WildcardPatternError(ValueError):
    """The typed wildcard pattern isn't usable; the message is shown to
    the admin as-is."""


def wildcard_to_pattern(text: str) -> str:
    """Turns an admin-typed domain with optional `*` wildcards into the
    stored pattern: `*mqtt*.facebook.com` ->
    `[a-z0-9_-]*mqtt[a-z0-9_-]*\\.facebook\\.com`. Dots become literal
    (`\\.`), so nobody has to know a regex dot matches anything. `\\.`
    and `\\-` in the input are accepted as the plain characters, so an
    already-escaped domain (`crunchyroll\\.com`) stores exactly as before.

    Refuses a wildcard in the registrable name or its ending -- the last
    two labels, or three under a country ending like co.uk: `*.com`,
    `facebook.*` or `*.co.uk` would reach far past what anyone means (in
    Global Allow, every .com site). Raw regex mode is the deliberate
    escape hatch."""
    s = text.strip().lower().replace("\\.", ".").replace("\\-", "-").rstrip(".")
    s = re.sub(r"\*+", "*", s)
    if not s:
        raise WildcardPatternError("Enter a domain, e.g. example.com.")
    if not _WILDCARD_INPUT.match(s):
        raise WildcardPatternError(
            "Use only letters, numbers, hyphens, dots and * wildcards (e.g. *.example.com). "
            "For a regular expression, tick \"Regular expression (advanced)\"."
        )
    labels = s.split(".")
    # A bare ending (`com`, `co.uk`) covers exactly as much as `*.com` /
    # `*.co.uk`, since every pattern also matches all subdomains -- it was
    # accepted while those were refused (internal #110).
    if len(labels) < 2 or (len(labels) == 2 and len(labels[-1]) == 2 and labels[0] in _SECOND_LEVEL_SUFFIX_LABELS):
        raise WildcardPatternError(
            "Spell out the site's own name and ending (like example.com or example.co.uk) -- "
            "an ending on its own would cover every site under it."
        )
    fixed = 2
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL_SUFFIX_LABELS:
        fixed = 3
    if any("*" in label for label in labels[-fixed:]):
        raise WildcardPatternError(
            "Spell out the site's own name and ending (like example.com or example.co.uk) -- a "
            "wildcard there would cover every site under that ending."
        )
    return r"\.".join(label.replace("*", WILDCARD_LABEL_REGEX) for label in labels)


def _read_wildcard(pattern: str) -> tuple[str, bool] | None:
    """(wildcard text, whether it had a bare `.`) for a stored pattern made
    only of labels, escaped dots and label wildcards; None for anything
    else. A bare `.` is a regex "any character", not a dot."""
    out = []
    bare_dot = False
    i = 0
    while i < len(pattern):
        for token in _LABEL_WILDCARDS:
            if pattern.startswith(token, i):
                out.append("*")
                i += len(token)
                break
        else:
            if pattern.startswith("\\.", i) or pattern.startswith("\\-", i):
                out.append(pattern[i + 1])
                i += 2
                continue
            ch = pattern[i]
            if not (ch.isascii() and (ch.isalnum() or ch in ".-_")):
                return None
            bare_dot = bare_dot or ch == "."
            out.append(ch.lower())
            i += 1
    text = "".join(out)
    return (text, bare_dot) if _WILDCARD_INPUT.match(text) else None


def pattern_to_wildcard(pattern: str) -> str | None:
    """The wildcard form of a stored pattern, for display and editing, or
    None if it isn't one (a hand-written regex, shown raw with a badge).
    A pattern with a bare `.` isn't one: it matches lookalikes the
    wildcard text wouldn't (`[a-z0-9-]*.fbcdn.net` matches
    evilfbcdn.net), so showing it as `*.fbcdn.net` would understate it.
    db.py's startup migration rewrites such legacy patterns with
    escape_legacy_dots(), so this only shows up for ones it couldn't."""
    read = _read_wildcard(pattern)
    if read is None or read[1]:
        return None
    return read[0]


def escape_legacy_dots(pattern: str) -> str | None:
    """The escaped rewrite of a legacy plain-domain pattern stored with bare
    dots (every domain typed before wildcard input existed), or None if
    there's nothing to rewrite. Narrows it to exactly what its wildcard
    text says: `facebook.com` stops matching `facebookxcom`."""
    read = _read_wildcard(pattern)
    if read is None or not read[1]:
        return None
    try:
        return wildcard_to_pattern(read[0])
    except WildcardPatternError:
        return None


@functools.lru_cache(maxsize=1024)
def _domain_regex(pattern: str) -> re.Pattern[str] | None:
    """Compile a stored domain pattern as an anchored domain-suffix match.

    A stored pattern (e.g. ``crunchyroll\\.com``) matches that host and any
    subdomain of it, but NOT ``evilcrunchyroll.com`` and NOT
    ``crunchyroll.com.attacker.example`` -- the match has to begin on a
    label boundary and run to the end of the hostname. Without this,
    ``re.search`` treated every pattern as an unanchored substring and any
    FQDN containing an allowed string (``evil-jsdelivr.net`` vs the seeded
    ``jsdelivr\\.net``) slipped through the allowlist.

    Returns None for a pattern that isn't a valid regex; find_domain then
    skips it rather than raising.
    """
    try:
        return re.compile(domain_suffix_regex_body(pattern), re.IGNORECASE)
    except re.error:
        return None


# A stored pattern that is a plain domain: labels of letters, digits, `_` and plain or escaped
# hyphens, joined by escaped dots. A bare `.` is a regex "any character", so it stays a regex.
_LITERAL_PATTERN = re.compile(r"(?:[A-Za-z0-9_]|\\-|-)+(?:\\\.(?:[A-Za-z0-9_]|\\-|-)+)*")


@functools.lru_cache(maxsize=4096)
def is_literal_pattern(pattern: str) -> bool:
    return _LITERAL_PATTERN.fullmatch(pattern) is not None


def _domain_matches(pattern: str, hostname: str, *, when_slow: bool = False) -> bool:
    """A plain domain has nothing to backtrack over, so only other patterns
    pay for the guard: on a thread that is a pipe round trip per row.
    `when_slow`: see _search_with_timeout()."""
    rx = _domain_regex(pattern)
    if rx is None:
        return False

    if is_literal_pattern(pattern):
        return rx.search(hostname) is not None

    return _search_with_timeout(rx, hostname, when_slow=when_slow)


@functools.lru_cache(maxsize=2048)
def _path_regex(pattern: str) -> re.Pattern[str] | None:
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error:
        return None


class _RegexTimedOut(Exception):
    """Raised internally by _search_with_timeout()'s own alarm handler --
    never escapes that function."""


_PATH_MATCH_TIMEOUT_SECONDS = 0.5

# How long _RegexWorker._start() waits for a fresh worker's ready line.
# Kept separate from _PATH_MATCH_TIMEOUT_SECONDS so interpreter startup
# (slow on a loaded box) never eats the per-search budget: the first
# search after a start or restart used to time out and fail closed
# wrongly (seen in CI 2026-10-16).
_REGEX_WORKER_STARTUP_TIMEOUT_SECONDS = 5.0

# Source for the off-main-thread regex worker: a bare interpreter (`-I`,
# isolated mode) that imports only `re` and `json`. It deliberately never
# imports this project: the old multiprocessing "spawn" worker re-imported
# the parent's __main__ -- dashboard.py, with its module-level init_db()
# and bootstrap_admin() -- once per pattern, ~0.45 s each (internal #62).
_REGEX_WORKER_SOURCE = """
import json, re, sys
sys.stdout.write("R\\n")
sys.stdout.flush()
for line in sys.stdin:
    try:
        req = json.loads(line)
        ok = re.compile(req["p"], req["f"]).search(req["t"]) is not None
    except Exception:
        ok = False
    sys.stdout.write("1\\n" if ok else "0\\n")
    sys.stdout.flush()
"""


class _RegexWorker:
    """One long-lived worker process for guarded regex searches off the
    main thread. Python threads can't be killed, so a search stuck in
    catastrophic backtracking has to run in a process that can be: on a
    timeout the worker is killed and the next call starts a fresh one.
    Serialized by a lock (waitress runs many request threads)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._replies: queue.Queue[str] = queue.Queue()

    def _start(self) -> None:
        self._proc = subprocess.Popen(
            [sys.executable, "-I", "-c", _REGEX_WORKER_SOURCE],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        self._replies = queue.Queue()
        proc, replies = self._proc, self._replies

        def _pump() -> None:
            for line in proc.stdout:
                replies.put(line.strip())

        threading.Thread(target=_pump, daemon=True).start()
        # Wait for the ready line before any search is sent, so the
        # search's own timeout covers only the search. No ready line in
        # time raises, and search() kills the worker and fails closed.
        if replies.get(timeout=_REGEX_WORKER_STARTUP_TIMEOUT_SECONDS) != "R":
            raise RuntimeError("regex worker sent no ready line")

    def search(self, pattern: str, flags: int, text: str, when_slow: bool = False) -> bool:
        with self._lock:
            try:
                if self._proc is None or self._proc.poll() is not None:
                    self._start()
                self._proc.stdin.write(json.dumps({"p": pattern, "f": flags, "t": text}) + "\n")
                self._proc.stdin.flush()
                return self._replies.get(timeout=_PATH_MATCH_TIMEOUT_SECONDS) == "1"
            except Exception:
                # Timed out (or the worker died or never became ready):
                # kill it so a stuck search stops using a core; the next
                # call starts afresh.
                if self._proc is not None:
                    self._proc.kill()
                    self._proc = None
                return when_slow


_REGEX_WORKER = _RegexWorker()


def _search_in_subprocess(rx: re.Pattern[str], text: str, when_slow: bool = False) -> bool:
    """The non-main-thread fallback for _search_with_timeout() -- see
    that function's own comment for why a guard is needed at all. Runs
    the search in a separate, killable process (_RegexWorker), since a
    thread stuck in catastrophic backtracking can't be stopped. A timeout
    or any unexpected error returns `when_slow`, same as the SIGALRM path
    below."""
    return _REGEX_WORKER.search(rx.pattern, rx.flags, text, when_slow)


def _search_with_timeout(rx: re.Pattern[str], text: str, *, when_slow: bool = False) -> bool:
    """Same as rx.search(text) is not None, but bounded: domain_paths
    patterns are admin-supplied and only validated by re.compile()
    succeeding, never checked for a catastrophic-backtracking shape
    (e.g. nested/overlapping quantifiers). Python's stdlib `re` has no
    linear-time guarantee the way RE2 does, and this project's common/
    modules are deliberately stdlib-only (see common/auth.py's own
    docstring on why -- the proxy container must never need pip), so a
    third-party guaranteed-linear engine isn't an option here.

    Returns bool, not re.Match -- every call site only ever checks
    truthiness, and a real re.Match object isn't picklable across the
    subprocess boundary the non-main-thread path uses.

    The actual attacker-facing risk: proxy/authz_helper.py's decide()
    (via PolicySnapshot.path_allowed(), common/policy_snapshot.py) runs
    this against the CLIENT-controlled request path on every bump-mode HTTP
    request, inside one of Squid's pooled `children-max=20` helper
    subprocesses -- a hung match there stalls that one child
    indefinitely, and enough hung children measurably degrade every
    other in-flight bump-mode decision.

    Uses SIGALRM (Unix only, and only callable from the interpreter's
    main thread) since that's the actual context authz_helper.py runs
    in -- a single-threaded subprocess reading stdin in a loop, never
    multi-threaded. Falls back to an UNGUARDED search (never silently
    skipping the match, just not time-bounding it) on Windows (SIGALRM
    doesn't exist there -- fine, since proxy/ only ever actually runs on
    Linux, see the internal contributor notes).

    On a non-main thread (`signal.signal()` raises ValueError there),
    routes to _search_in_subprocess() instead of an unguarded search --
    see that function's own comment for why a process. This matters
    because find_categories_for_hostname() below is called live from
    dashboard.py's route handlers and dns_report_sync.py, both
    running on waitress's multi-threaded worker pool.

    A timeout (either path) returns `when_slow`: the caller passes the
    answer that fails closed for it. False for a match that allows (a path
    rule, a category exemption); True for one that restricts (the site row
    or block category a host falls under), because "no match" there means
    the unconfigured default-allow (internal #463).
    """
    if not hasattr(signal, "SIGALRM"):
        return rx.search(text) is not None

    # A stalled process can take the alarm after the search has returned,
    # while the timer is being turned off, outside the except below; by
    # then the answer stands, so a late alarm is ignored.
    searching = True

    def _on_alarm(signum, frame):
        if searching:
            raise _RegexTimedOut()

    try:
        previous_handler = signal.signal(signal.SIGALRM, _on_alarm)
    except ValueError:
        # Not the main thread -- signal handlers can't be installed
        # here at all.
        return _search_in_subprocess(rx, text, when_slow)

    try:
        signal.setitimer(signal.ITIMER_REAL, _PATH_MATCH_TIMEOUT_SECONDS)
        try:
            found = rx.search(text) is not None
            searching = False
        except _RegexTimedOut:
            return when_slow
        return found
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)


def restricts_when_slow(domain_row: sqlite3.Row) -> bool:
    """Whether a domains row whose pattern timed out counts as matching.
    A splice or bump row restricts the host, so it does; a trusted row only
    loosens it, so it doesn't (internal #463)."""
    return domain_row["mode"] != "trusted"


def find_domain(conn: sqlite3.Connection, hostname: str) -> sqlite3.Row | None:
    """Return the first domains row whose pattern matches hostname, or None.

    Patterns are regexes anchored as a domain suffix (see _domain_regex).
    Rows are checked in insertion order (id ASC); first match wins.
    """
    hostname = (hostname or "").strip().rstrip(".").lower()
    if not hostname:
        return None
    for row in conn.execute("SELECT * FROM domains ORDER BY id"):
        if _domain_matches(row["pattern"], hostname, when_slow=restricts_when_slow(row)):
            return row
    return None


def path_allowed(conn: sqlite3.Connection, domain_id: int, path: str) -> bool:
    path = path or "/"
    for row in conn.execute(
        "SELECT pattern FROM domain_paths WHERE domain_id = ?", (domain_id,)
    ):
        rx = _path_regex(row["pattern"])
        if rx is not None and _search_with_timeout(rx, path):
            return True
    return False


def user_has_domain(conn: sqlite3.Connection, user_id: int, domain_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM user_domains WHERE user_id = ? AND domain_id = ?",
        (user_id, domain_id),
    ).fetchone()
    return row is not None


def group_has_domain(conn: sqlite3.Connection, group_id: int, domain_id: int) -> bool:
    """group_domains mirrors user_domains exactly. Consulted by proxy
    enforcement via device_domain_reason() below."""
    row = conn.execute(
        "SELECT 1 FROM group_domains WHERE group_id = ? AND domain_id = ?",
        (group_id, domain_id),
    ).fetchone()
    return row is not None


def device_has_domain(conn: sqlite3.Connection, device_id: int, domain_id: int) -> bool:
    """device_domains grants one specific device access directly,
    independent of any user/group assignment. Consulted by proxy
    enforcement via device_domain_reason() below."""
    row = conn.execute(
        "SELECT 1 FROM device_domains WHERE device_id = ? AND domain_id = ?",
        (device_id, domain_id),
    ).fetchone()
    return row is not None


def device_domain_reason(conn: sqlite3.Connection, device: sqlite3.Row, domain: sqlite3.Row) -> str | None:
    """The specific reason `device` is authorized for `domain`, or None if
    it isn't authorized by any axis. Checked in this order: is_global, then
    per-user (if device has a user_id), then per-group (if device has a
    group_id), then per-device direct assignment -- the first thing that
    matches wins.

    The single shared source of truth for this check, used by both proxy
    helpers (which resolve the *device* first, see
    device_identity.resolve_device()) and controller/dns_rules.py's
    DomainDenyRules -- one place that knows all four axes, so
    Squid and the DNS policy can never drift out of sync on what "authorized"
    means.

    Returns a reason string (not a bare bool) so callers get their log
    line's reason for free, matching the existing "global_domain"/
    "user_domain" vocabulary and extending it with "group_domain"/
    "device_domain" for the other two axes.
    """
    if domain["is_global"]:
        return "global_domain"
    if device["user_id"] is not None and user_has_domain(conn, device["user_id"], domain["id"]):
        return "user_domain"
    if device["group_id"] is not None and group_has_domain(conn, device["group_id"], domain["id"]):
        return "group_domain"
    if device_has_domain(conn, device["id"], domain["id"]):
        return "device_domain"
    return None


def user_has_allowlist_entry(conn: sqlite3.Connection, user_id: int, allowlist_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM user_adguard_allowlist WHERE user_id = ? AND allowlist_id = ?",
        (user_id, allowlist_id),
    ).fetchone()
    return row is not None


def group_has_allowlist_entry(conn: sqlite3.Connection, group_id: int, allowlist_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM group_adguard_allowlist WHERE group_id = ? AND allowlist_id = ?",
        (group_id, allowlist_id),
    ).fetchone()
    return row is not None


def device_has_allowlist_entry(conn: sqlite3.Connection, device_id: int, allowlist_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM device_adguard_allowlist WHERE device_id = ? AND allowlist_id = ?",
        (device_id, allowlist_id),
    ).fetchone()
    return row is not None


def device_allowlist_reason(conn: sqlite3.Connection, device: sqlite3.Row, allowlist_row: sqlite3.Row) -> str | None:
    """Same shape and precedence as device_domain_reason() above, against
    adguard_allowlist/user_adguard_allowlist/group_adguard_allowlist/
    device_adguard_allowlist instead of domains/user_domains/etc. Used by
    controller/dns_rules.py's AlwaysAllowRules to decide
    which currently-bound devices a given Always Allow exception
    applies to -- an exception is a narrower, different claim than a
    domains-table grant (see adguard_allowlist's own schema comment), so
    this is a parallel check, not a reuse of device_domain_reason() itself.
    """
    if allowlist_row["is_global"]:
        return "global_allowlist"
    if device["user_id"] is not None and user_has_allowlist_entry(conn, device["user_id"], allowlist_row["id"]):
        return "user_allowlist"
    if device["group_id"] is not None and group_has_allowlist_entry(conn, device["group_id"], allowlist_row["id"]):
        return "group_allowlist"
    if device_has_allowlist_entry(conn, device["id"], allowlist_row["id"]):
        return "device_allowlist"
    return None


def normalize_domain_pattern(pattern: str) -> str:
    """Strips backslashes so two differently-escaped spellings of the same
    domain compare equal -- e.g. a subscription-sourced `category_domains`
    row stores `app-measurement\\.com` (the upstream list's own
    pre-escaped convention) while `re.escape()` on an admin-typed domain
    produces `app\\-measurement\\.com` (this Python's `re.escape()` also
    escapes a literal hyphen). Domain patterns only ever meaningfully
    escape characters that are harmless to strip for comparison purposes
    (`.`, `-`), so stripping every backslash is a safe, general comparison
    key regardless of which of this project's several pattern-writing
    paths (subscription sync, manual admin entry, `re.escape()`) produced
    either side.

    Shared between `dashboard.py` (duplicate-detection when adding an
    `adguard_allowlist`/`domains` entry -- confirmed live 2026-09-18:
    `app-measurement\\.com` and `app\\-measurement\\.com` both got added as
    separate rows, since the database's own UNIQUE constraint only catches
    an EXACT string match) and `controller/dns_rules.py` (matching an
    `adguard_allowlist` entry against a `category_domains`/`domains`
    pattern it should except, and `category_overrides`'s own equivalent
    check) -- one definition so both sides of a comparison always agree
    on what counts as "the same domain," instead of two independently
    written normalizers silently drifting apart."""
    return pattern.replace("\\", "")


# Real category blocklists range from tens to ~953K domains. A category
# over this many domains behaves like a filter list in the DNS policy
# (controller/dns_rules.py CategoryRules, yields_to_bypass): any matching
# Always Allow entry lifts it and it shows no block page; at or under it,
# only an exact-pattern exception lifts it. Any category can be assigned
# to anyone: the Everyone-only limit went with the move from AdGuard.
# Shared here because the controller and the dashboard both need it.
MAX_SCOPED_CATEGORY_DOMAINS = 5000

# How many domains a category's list holds, as a column of a query over
# `categories c` (internal #463).
CATEGORY_DOMAIN_COUNT_SQL = "(SELECT COUNT(*) FROM category_domains cd WHERE cd.category_id = c.id)"


def category_applies_to_device(conn: sqlite3.Connection, device: sqlite3.Row, category: sqlite3.Row) -> bool:
    """Whether `category` is blocked for `device` -- the OPPOSITE polarity
    from device_domain_reason() above (that's an allow-list; this is a
    block-list). True if `category.is_global`, or device's user/group/id
    has a row in category_users/category_groups/category_devices. Mirrors
    device_domain_reason()'s explicit per-axis style rather than one
    generic parameterized helper, matching this module's own established
    idiom."""
    if category["is_global"]:
        return True
    if device["user_id"] is not None:
        row = conn.execute(
            "SELECT 1 FROM category_users WHERE category_id = ? AND user_id = ?",
            (category["id"], device["user_id"]),
        ).fetchone()
        if row is not None:
            return True
    if device["group_id"] is not None:
        row = conn.execute(
            "SELECT 1 FROM category_groups WHERE category_id = ? AND group_id = ?",
            (category["id"], device["group_id"]),
        ).fetchone()
        if row is not None:
            return True
    row = conn.execute(
        "SELECT 1 FROM category_devices WHERE category_id = ? AND device_id = ?",
        (category["id"], device["id"]),
    ).fetchone()
    return row is not None


# Whether a stored pattern is a hand-typed custom regex, not a plain
# re.escape()'d domain: that holds only letters, digits, `_` and `-`
# once its escaped dots and hyphens (`\.`, `\-`) are taken out, and
# anything else left (`[`, `{`, `^`, `\d`, a bare dot, ...) is regex.
# Used by find_categories_for_hostname()'s slow path below to cheaply
# skip the overwhelming majority of rows.
_COMPLEX_PATTERN_SQL = r"replace(replace(pattern, '\.', ''), '\-', '') GLOB '*[^a-zA-Z0-9_-]*'"


def _candidate_exact_patterns(hostname: str) -> list[str]:
    """Every re.escape()'d suffix of `hostname`, most-specific first --
    e.g. "www.example.com" -> ["www\\.example\\.com", "example\\.com",
    "com"]. Exact string equality against one of these reproduces
    _domain_regex()'s suffix-anchored match semantics
    (`(?:^|\\.)(?:pattern)\\Z`) for the common case where the stored
    pattern is a plain re.escape()'d literal domain, letting
    find_categories_for_hostname() check it (through
    stored_suffix_spellings(), which adds the unescaped-hyphen spelling)
    via an indexed SQL equality lookup instead of compiling and running a
    regex per row.

    Only suffixes a DNS name can have: a made-up 64,000-character name has
    tens of thousands of longer ones, gigabytes of text (internal #823). It still
    matches every category it is under."""
    if len(hostname) > MAX_NAME_LENGTH:
        hostname = hostname[-(MAX_NAME_LENGTH + 1):].partition(".")[2]
    labels = hostname.split(".")
    return [re.escape(".".join(labels[i:])) for i in range(len(labels))]


def stored_suffix_spellings(hostname: str) -> list[str]:
    r"""Every plain category entry that covers `hostname`, in each spelling a writer stores: the escaped
    suffixes (_candidate_exact_patterns()) and, for a hyphenated one, the hand-added spelling with the
    hyphens unescaped (wildcard_to_pattern() writes `my-site\.com`; re.escape() writes `my\-site\.com`)."""
    candidates = _candidate_exact_patterns(hostname)
    return candidates + [c.replace(r"\-", "-") for c in candidates if r"\-" in c]


def literal_spellings(domain: str) -> list[str]:
    r"""Every spelling a writer may store `domain` in as a plain pattern,
    its dots and its hyphens each escaped or not (`my\-site\.com`,
    `my-site\.com`, ...): normalize_domain_pattern() gives `domain` back
    for each. For an indexed equality lookup where comparing
    normalize_domain_pattern(pattern) would read every row."""
    dots = (domain.replace(".", r"\."), domain)
    return list(dict.fromkeys(form for dotted in dots for form in (dotted.replace("-", r"\-"), dotted)))


def category_blocking(conn: sqlite3.Connection, hostname: str) -> str | None:
    """The category behind a household DNS block of `hostname`, by today's
    lists: a block stores no cause. None for a site with its own bump or
    splice row on the Domains page (its block is that site not being given
    to the device) and for one no category lists."""
    site = find_domain(conn, hostname)
    if site is not None and site["mode"] in ("bump", "splice"):
        return None

    listed = [m for m in find_categories_for_hostname(conn, hostname) if not m["overridden"]]
    return listed[0]["category"]["name"] if listed else None


def find_categories_for_hostname(conn: sqlite3.Connection, hostname: str) -> list[dict]:
    """Every category whose domain list currently matches `hostname` --
    i.e. would block it, once that category is actually assigned to
    someone (is_global, or via category_users/groups/devices; this
    function doesn't check that part, only "is this domain a member").
    Backs the Categories page's cross-category lookup tool, letting an
    admin check whether a domain (e.g. facebook.com) is listed in more
    than one category without opening each one individually.

    Two passes instead of one linear scan, since a single category can
    have hundreds of thousands of domains:

    1. **Fast path**: every candidate suffix of `hostname`
       (`_candidate_exact_patterns()`) is re.escape()'d and checked via
       one indexed `pattern IN (...)` SQL query across ALL categories at
       once (`idx_category_domains_pattern`, common/db.py) -- an exact
       string-equality lookup, not a regex, correctly reproducing
       `_domain_regex()`'s suffix-anchored semantics for any row that's
       a plain literal domain. This alone resolves essentially every
       real row: every `category_fetch.py`-synced and
       `seed_defaults.py`-seeded row is a plain `re.escape()`d literal.
    2. **Slow path**, only for categories the fast path didn't already
       match: real `_domain_regex()` + `_search_with_timeout()`
       evaluation, but scoped to just the rows flagged by
       `_COMPLEX_PATTERN_SQL` as NOT looking like a plain literal -- a
       hand-typed custom regex the fast path can't recognize via exact
       equality. This is a tiny fraction of rows in any real deployment,
       so the remaining linear scan stays cheap.

    Flags a match that's also covered by that category's own
    `category_overrides` (an admin-added exception -- the category's
    list technically includes it, but it's never actually blocked by
    that category) rather than silently omitting or including it
    unqualified, so the result reflects what's really configured either
    way.

    Returns one dict per matching category: {"category": <row>,
    "pattern": <the specific category_domains pattern that matched>,
    "overridden": <bool>}, sorted by category name -- there's no "first
    match wins" concept here, every matching category matters.
    """
    hostname = (hostname or "").strip().rstrip(".").lower()
    if not hostname:
        return []

    categories_by_id = {row["id"]: row for row in conn.execute("SELECT * FROM categories")}
    if not categories_by_id:
        return []

    matched_pattern_by_category: dict[int, str] = {}

    # Both spellings of a hyphenated name: otherwise a hand-added
    # hyphenated domain was invisible to this lookup (the internal planning notes).
    candidates = stored_suffix_spellings(hostname)
    placeholders = ",".join("?" for _ in candidates)
    for row in conn.execute(
        f"SELECT category_id, pattern FROM category_domains WHERE pattern IN ({placeholders})",
        candidates,
    ):
        matched_pattern_by_category.setdefault(row["category_id"], row["pattern"])

    still_unmatched = [cid for cid in categories_by_id if cid not in matched_pattern_by_category]
    if still_unmatched:
        # source = 'manual' narrows this scan further, safely: every
        # category_fetch.py-synced ('subscription') row is always
        # re.escape()'d by construction, so it can NEVER match the
        # complex-pattern check -- only a hand-typed manual addition
        # ever could. Subscription rows are the huge majority of real
        # data, so skipping them here matters. A blocked service's
        # category (categories.service_id) is the exception: its
        # 'subscription' rows include the service's wildcard names, so its
        # rows are scanned too, in a second query (the partial index
        # idx_category_domains_manual serves only the first).
        id_placeholders = ",".join("?" for _ in still_unmatched)
        manual_rows = conn.execute(
            f"SELECT category_id, pattern FROM category_domains "
            f"WHERE category_id IN ({id_placeholders}) AND source = 'manual' AND {_COMPLEX_PATTERN_SQL}",
            still_unmatched,
        ).fetchall()
        service_rows = conn.execute(
            f"SELECT category_id, pattern FROM category_domains "
            f"WHERE category_id IN (SELECT id FROM categories WHERE id IN ({id_placeholders}) "
            f"AND service_id IS NOT NULL) AND source = 'subscription' AND {_COMPLEX_PATTERN_SQL}",
            still_unmatched,
        ).fetchall()
        for row in manual_rows + service_rows:
            if row["category_id"] in matched_pattern_by_category:
                continue  # already matched by another complex row in this same category
            rx = _domain_regex(row["pattern"])
            if rx is not None and _search_with_timeout(rx, hostname, when_slow=True):
                matched_pattern_by_category[row["category_id"]] = row["pattern"]

    matches = []
    for category_id, pattern in matched_pattern_by_category.items():
        overridden = False
        for row in conn.execute(
            "SELECT pattern FROM category_overrides WHERE category_id = ?", (category_id,)
        ):
            if _domain_matches(row["pattern"], hostname):
                overridden = True
                break
        matches.append({"category": categories_by_id[category_id], "pattern": pattern, "overridden": overridden})
    matches.sort(key=lambda m: m["category"]["name"])
    return matches


def schedule_applies_to_target(
    conn: sqlite3.Connection, schedule: sqlite3.Row,
    *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
) -> bool:
    """Whether `schedule` targets this user/group/device -- same
    is_global-or-junction-table logic schedule_applies_to_device() below
    uses, but for a caller that only has a user id (no specific device in
    hand -- e.g. the user detail page's "what's active for this kid right
    now" display) and doesn't need to fabricate one. Says nothing about
    whether the schedule's time window is currently active -- see
    common/schedule_eval.py's schedule_is_active() for that, a
    deliberately separate concern (this is "who," that is "when")."""
    if schedule["is_global"]:
        return True
    if user_id is not None:
        row = conn.execute(
            "SELECT 1 FROM schedule_users WHERE schedule_id = ? AND user_id = ?",
            (schedule["id"], user_id),
        ).fetchone()
        if row is not None:
            return True
    if group_id is not None:
        row = conn.execute(
            "SELECT 1 FROM schedule_groups WHERE schedule_id = ? AND group_id = ?",
            (schedule["id"], group_id),
        ).fetchone()
        if row is not None:
            return True
    if device_id is not None:
        row = conn.execute(
            "SELECT 1 FROM schedule_devices WHERE schedule_id = ? AND device_id = ?",
            (schedule["id"], device_id),
        ).fetchone()
        if row is not None:
            return True
    return False


def schedule_applies_to_device(conn: sqlite3.Connection, device: sqlite3.Row, schedule: sqlite3.Row) -> bool:
    """Whether `schedule` targets `device` -- thin wrapper over
    schedule_applies_to_target() using the device's own user_id/group_id/
    id, kept as the device-shaped entry point every existing enforcement
    call site (controller/policy_state.py, controller/dns_rules.py)
    already uses."""
    return schedule_applies_to_target(
        conn, schedule, user_id=device["user_id"], group_id=device["group_id"], device_id=device["id"]
    )


def user_has_show(conn: sqlite3.Connection, user_id: int, series_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM user_shows WHERE user_id = ? AND series_id = ?",
        (user_id, series_id.upper()),
    ).fetchone()
    return row is not None


def ip_in_configured_lan(conn: sqlite3.Connection, ip_str: str, *, tunnel: bool = False) -> bool:
    """Check a client IP against the (dashboard-editable) local_network
    setting -- space-separated CIDRs, e.g. "192.168.1.0/24 10.0.0.0/24".

    An empty setting means the operator has disabled the LAN check (access
    is then controlled by the device's identity and rules alone). This matters
    under Docker bridge / Docker Desktop, where the proxy sees an internal
    gateway address rather than the real client IP and every request would
    otherwise be rejected as outside_lan.

    `tunnel=True` also accepts the tunnel range while protection away from
    home is on (internal #214, common/tunnel.py). Only the proxy helpers, which
    check a phone's own traffic, pass it; binding discovery must never
    record a tunnel address as a LAN device.
    """
    from db import get_setting  # local import: callers that don't need db stay light

    if tunnel:
        import tunnel as tunnel_peers  # local, as above

        if tunnel_peers.in_range(conn, ip_str):
            return True
    return ip_in_local_network(get_setting(conn, "local_network"), ip_str)


def ip_in_local_network(setting: str | None, ip_str: str) -> bool:
    """`ip_str` against a local_network setting's value; an empty one
    means the check is disabled."""
    raw = (setting or "").strip()
    if not raw:
        return True
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for cidr in raw.split():
        try:
            if ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False
