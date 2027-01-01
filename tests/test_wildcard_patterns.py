"""common/matching.py's wildcard domain input (internal #26):
wildcard_to_pattern() turns what an admin types into the stored regex
body, pattern_to_wildcard() turns it back for display."""
from __future__ import annotations

import re

import pytest

import matching


def _matches(wildcard: str, host: str) -> bool:
    body = matching.domain_suffix_regex_body(matching.wildcard_to_pattern(wildcard))
    return re.search(body, host, re.IGNORECASE) is not None


@pytest.mark.parametrize("typed, stored", [
    ("facebook.com", r"facebook\.com"),
    ("Facebook.COM.", r"facebook\.com"),
    ("*mqtt*.facebook.com", r"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com"),
    ("*.fbcdn.net", r"[a-z0-9_-]*\.fbcdn\.net"),
    ("a**b.example.com", r"a[a-z0-9_-]*b\.example\.com"),
    # Already-escaped input stores exactly as it always has.
    (r"crunchyroll\.com", r"crunchyroll\.com"),
    (r"app\-measurement\.com", r"app-measurement\.com"),
])
def test_wildcard_to_pattern(typed, stored):
    assert matching.wildcard_to_pattern(typed) == stored


def test_a_plain_domain_covers_itself_and_every_subdomain_but_not_lookalikes():
    assert _matches("facebook.com", "facebook.com")
    assert _matches("facebook.com", "graph.facebook.com")
    assert not _matches("facebook.com", "evilfacebook.com")
    # The dot is literal now; a regex dot would have matched this.
    assert not _matches("facebook.com", "facebookxcom")


def test_star_matches_within_one_label():
    assert _matches("*mqtt*.facebook.com", "edge-mqtt-z.facebook.com")
    assert _matches("*graph.facebook.com", "graph.facebook.com")
    assert _matches("*graph.facebook.com", "b-graph.facebook.com")
    assert not _matches("*graph.facebook.com", "graph.facebook.com.evil.net")


def test_leading_star_dot_means_subdomains_only():
    assert _matches("*.fbcdn.net", "static.fbcdn.net")
    assert _matches("*.fbcdn.net", "a.b.fbcdn.net")
    assert not _matches("*.fbcdn.net", "fbcdn.net")


@pytest.mark.parametrize("typed", [
    "*.com", "facebook.*", "*", "*.*", "*.co",
    # Country endings with a second level: *.co.uk is every .co.uk site.
    "*.co.uk", "*.com.au", "*bbc.co.uk", "bbc.*.uk",
    # A bare ending is just as broad (internal #110).
    "com", "co.uk", "uk",
])
def test_wildcards_may_not_cover_a_whole_ending(typed):
    with pytest.raises(matching.WildcardPatternError, match="own name and ending"):
        matching.wildcard_to_pattern(typed)


@pytest.mark.parametrize("typed", ["*.bbc.co.uk", "*.example.com", "*.example.io", "*cdn.example.de"])
def test_wildcards_below_the_sites_own_name_are_fine(typed):
    matching.wildcard_to_pattern(typed)


@pytest.mark.parametrize("typed", ["", "   ", ".", "a b.com", "foo[.com", "^foo.com$", "(a|b).com", "a..com"])
def test_rejects_anything_that_is_not_a_domain_with_wildcards(typed):
    with pytest.raises(matching.WildcardPatternError):
        matching.wildcard_to_pattern(typed)


@pytest.mark.parametrize("stored, shown", [
    (r"facebook\.com", "facebook.com"),
    (r"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com", "*mqtt*.facebook.com"),
    # Hand-typed regexes from the 2026-09-21 Messenger Kids fix.
    (r"[a-z0-9-]*graph\.facebook\.com", "*graph.facebook.com"),
    (r"app\-measurement\.com", "app-measurement.com"),
])
def test_pattern_to_wildcard(stored, shown):
    assert matching.pattern_to_wildcard(stored) == shown


@pytest.mark.parametrize("stored", ["facebook.com", "[a-z0-9-]*.fbcdn.net"])
def test_a_bare_dot_is_not_shown_as_a_wildcard(stored):
    """A bare dot matches any character, so the wildcard text would
    understate what the pattern allows."""
    assert matching.pattern_to_wildcard(stored) is None


@pytest.mark.parametrize("stored, escaped", [
    ("facebook.com", r"facebook\.com"),
    ("[a-z0-9-]*.fbcdn.net", r"[a-z0-9_-]*\.fbcdn\.net"),
    (r"graph.facebook\.com", r"graph\.facebook\.com"),
])
def test_escape_legacy_dots(stored, escaped):
    assert matching.escape_legacy_dots(stored) == escaped
    assert not re.search(matching.domain_suffix_regex_body(escaped), "evilfbcdn.net")


@pytest.mark.parametrize("stored", [r"facebook\.com", r"app\-measurement\.com", "^foo$", r"(a|b)\.com"])
def test_escape_legacy_dots_leaves_everything_else_alone(stored):
    assert matching.escape_legacy_dots(stored) is None


def test_the_startup_migration_escapes_legacy_patterns(conn):
    import db
    conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES ('[a-z0-9-]*.fbcdn.net', 1, ?)",
        (db.now_iso(),),
    )
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES ('example.com', 'splice', 'generic', 1, ?)",
        (db.now_iso(),),
    )
    # An escaped twin already exists: the legacy row is left alone.
    for p in ("dup.com", r"dup\.com"):
        conn.execute(
            "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'splice', 'generic', 1, ?)",
            (p, db.now_iso()),
        )

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    assert conn.execute("SELECT pattern FROM adguard_allowlist").fetchone()[0] == r"[a-z0-9_-]*\.fbcdn\.net"
    patterns = {r[0] for r in conn.execute("SELECT pattern FROM domains")}
    assert {r"example\.com", "dup.com", r"dup\.com"} <= patterns


def test_the_startup_migration_anchors_a_stale_homepage_path_rule(conn):
    """A homepage approval stored as `^/` before 2026-09-19 opened the whole
    site (found live on asurascans.com); startup rewrites it to `^/$`."""
    import db
    domain_ids = []
    for p in (r"stale\.com", r"both\.com"):
        conn.execute(
            "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'bump', 'generic', 1, ?)",
            (p, db.now_iso()),
        )
        domain_ids.append(conn.execute("SELECT id FROM domains WHERE pattern = ?", (p,)).fetchone()[0])
    stale, both = domain_ids
    for domain_id, pattern in ((stale, "^/"), (stale, r"^/comics/one\-comic"), (both, "^/"), (both, "^/$")):
        conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain_id, pattern))

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    def rules(domain_id):
        return {r[0] for r in conn.execute("SELECT pattern FROM domain_paths WHERE domain_id = ?", (domain_id,))}

    assert rules(stale) == {"^/$", r"^/comics/one\-comic"}
    assert rules(both) == {"^/$"}
    assert matching.path_allowed(conn, stale, "/comics/one-comic/chapter/2")
    assert not matching.path_allowed(conn, stale, "/comics/another-comic")
    assert matching.path_allowed(conn, stale, "/")


@pytest.mark.parametrize("stored", ["^foo$", r"(a|b)\.com", r"ex\wmple\.com", "[a-z]+\\.com", ""])
def test_a_real_regex_has_no_wildcard_form(stored):
    assert matching.pattern_to_wildcard(stored) is None


@pytest.mark.parametrize("typed", ["facebook.com", "*mqtt*.facebook.com", "*.fbcdn.net", "a*b.example.com"])
def test_round_trip(typed):
    assert matching.pattern_to_wildcard(matching.wildcard_to_pattern(typed)) == typed
