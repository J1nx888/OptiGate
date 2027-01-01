"""common/category_fetch.py: fetching + parsing a category's
subscription_url into category_domains rows. All network access goes
through category_fetch._OPENER.open, which every test here replaces with
a fake."""
from __future__ import annotations

import re
import sqlite3

import db
import pytest

import category_fetch


class FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, n: int = -1) -> bytes:
        return self._body if n is None or n < 0 else self._body[:n]

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _insert_category(conn, name, subscription_url=None):
    conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 0, ?)",
        (name, subscription_url, db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT * FROM categories WHERE name = ?", (name,)).fetchone()


def test_fetch_and_sync_category_inserts_escaped_domains(monkeypatch, conn):
    category = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n||wager.example.org^\n"),
    )

    count = category_fetch.fetch_and_sync_category(conn, category)

    assert count == 2
    rows = conn.execute(
        "SELECT pattern, source FROM category_domains WHERE category_id = ? ORDER BY pattern", (category["id"],)
    ).fetchall()
    assert [r["pattern"] for r in rows] == [r"bet\.example\.com", r"wager\.example\.org"]
    assert all(r["source"] == "subscription" for r in rows)
    assert conn.execute("SELECT last_synced_at FROM categories WHERE id = ?", (category["id"],)).fetchone()[
        "last_synced_at"
    ] is not None


def test_resync_replaces_only_subscription_rows_leaves_manual_untouched(monkeypatch, conn):
    category = _insert_category(conn, "Adult", "https://example.invalid/adult.txt")
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (category["id"], r"admin\-added\.example", db.now_iso()),
    )
    conn.commit()

    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||first.example.com^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)

    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||second.example.com^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)

    rows = {r["pattern"]: r["source"] for r in conn.execute(
        "SELECT pattern, source FROM category_domains WHERE category_id = ?", (category["id"],)
    )}
    assert rows == {
        r"admin\-added\.example": "manual",
        r"second\.example\.com": "subscription",
    }
    assert r"first\.example\.com" not in rows, "stale subscription row from the first sync should be gone"


def test_manual_row_blocks_a_colliding_subscription_pattern(monkeypatch, conn):
    """UNIQUE(category_id, pattern) means INSERT OR IGNORE silently keeps
    the existing manual row rather than duplicating or overwriting it --
    a manual entry always wins for that exact pattern."""
    category = _insert_category(conn, "Social Media", "https://example.invalid/social.txt")
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (category["id"], r"tiktok\.com", db.now_iso()),
    )
    conn.commit()
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||tiktok.com^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)
    row = conn.execute(
        "SELECT source FROM category_domains WHERE category_id = ? AND pattern = ?",
        (category["id"], r"tiktok\.com"),
    ).fetchone()
    assert row["source"] == "manual"


def test_fetch_and_sync_category_raises_without_subscription_url(conn):
    category = _insert_category(conn, "AI")  # no subscription_url -- manual-only category
    with pytest.raises(category_fetch.CategoryFetchError):
        category_fetch.fetch_and_sync_category(conn, category)


def test_fetch_and_sync_category_skips_rewrite_when_content_is_unchanged(monkeypatch, conn):
    """A sync must not rewrite category_domains rows when the fetched
    content is unchanged (post-parse) from what's already stored -- some
    subscription lists run into the hundreds of thousands of domains, so
    an unconditional DELETE+INSERT on every sync is expensive. A second
    sync with reordered-but-identical content must leave the existing
    rows' ids untouched, since a real DELETE+INSERT would hand out fresh
    autoincrement ids."""
    category = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n||wager.example.org^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)
    first_ids = {
        r["pattern"]: r["id"]
        for r in conn.execute("SELECT id, pattern FROM category_domains WHERE category_id = ?", (category["id"],))
    }
    first_row = conn.execute("SELECT last_subscription_hash FROM categories WHERE id = ?", (category["id"],)).fetchone()
    assert first_row["last_subscription_hash"] is not None

    # Re-fetch the category row so it carries the hash the first sync
    # just wrote -- every real caller (dashboard.py, the controller's
    # category fetch loop) does a fresh SELECT * FROM
    # categories before each sync call, never reuses a stale row across
    # calls.
    category = conn.execute("SELECT * FROM categories WHERE id = ?", (category["id"],)).fetchone()
    # Same two domains, reordered -- a real upstream reordering with no
    # actual content change must still be recognized as "unchanged".
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||wager.example.org^\n||bet.example.com^\n"),
    )
    count = category_fetch.fetch_and_sync_category(conn, category)

    assert count == 2
    second_ids = {
        r["pattern"]: r["id"]
        for r in conn.execute("SELECT id, pattern FROM category_domains WHERE category_id = ?", (category["id"],))
    }
    assert second_ids == first_ids, "rows were rewritten even though the resulting domain set didn't change"
    second_row = conn.execute("SELECT last_synced_at, last_subscription_hash FROM categories WHERE id = ?", (category["id"],)).fetchone()
    assert second_row["last_subscription_hash"] == first_row["last_subscription_hash"]
    assert second_row["last_synced_at"] is not None, "a skipped-rewrite cycle must still advance last_synced_at"


def test_fetch_and_sync_category_still_rewrites_when_content_actually_changes(monkeypatch, conn):
    """Sibling case: a REAL content change must still trigger the
    rewrite -- the skip-when-unchanged fix must not get stuck skipping
    forever once a hash has been recorded."""
    category = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)

    category = conn.execute("SELECT * FROM categories WHERE id = ?", (category["id"],)).fetchone()
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n||newsite.example.com^\n"),
    )
    count = category_fetch.fetch_and_sync_category(conn, category)

    assert count == 2
    patterns = {
        r["pattern"]
        for r in conn.execute("SELECT pattern FROM category_domains WHERE category_id = ?", (category["id"],))
    }
    assert patterns == {r"bet\.example\.com", r"newsite\.example\.com"}


def test_sync_is_one_atomic_transaction_not_thousands_of_autocommits(monkeypatch, conn):
    """`conn` opens with isolation_level=None (common/db.py), so without
    an explicit transaction, every row of the executemany INSERT
    autocommits (and fsyncs) individually -- ruinous for a
    large subscription list. Proven here via the rollback path: a
    mid-transaction failure must leave category_domains and
    last_synced_at completely untouched, which is only possible if the
    delete+insert+update are genuinely one atomic unit."""
    category = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'subscription', ?)",
        (category["id"], r"old\.example\.com", db.now_iso()),
    )
    conn.commit()

    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n||wager.example.org^\n"),
    )

    # sqlite3.Connection's own methods are read-only on the real C type
    # (can't monkeypatch executemany itself, on the instance or the
    # class) -- failing inside the DELETE-to-INSERT window a different
    # way instead: re.escape() raising partway through building the rows
    # to insert, which happens after the real DELETE has already run
    # (inside the transaction) but before executemany or the UPDATE ever
    # get a chance to.
    def boom(domain):
        raise ValueError("simulated failure mid-transaction")

    monkeypatch.setattr(category_fetch.re, "escape", boom)

    with pytest.raises(ValueError):
        category_fetch.fetch_and_sync_category(conn, category)

    # The DELETE that ran before the simulated failure must have been
    # rolled back too, along with the old row still being there --
    # proving this, not just "the new rows never landed."
    rows = conn.execute(
        "SELECT pattern FROM category_domains WHERE category_id = ?", (category["id"],)
    ).fetchall()
    assert [r["pattern"] for r in rows] == [r"old\.example\.com"]
    assert conn.execute(
        "SELECT last_synced_at FROM categories WHERE id = ?", (category["id"],)
    ).fetchone()["last_synced_at"] is None


def test_size_cap_exceeded_raises(monkeypatch, conn):
    category = _insert_category(conn, "Huge", "https://example.invalid/huge.txt")
    monkeypatch.setattr(category_fetch, "MAX_RESPONSE_BYTES", 10)
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||this-is-way-too-long-for-the-cap.example^\n"),
    )
    with pytest.raises(category_fetch.CategoryFetchError):
        category_fetch.fetch_and_sync_category(conn, category)


def test_resolve_includes_is_a_no_op_when_no_include_lines_are_present(monkeypatch):
    """No extra fetch at all for the common case -- a source that never
    uses the v2fly include: convention must not pay any extra cost."""
    def _boom(url, timeout=None):
        raise AssertionError(f"must not fetch anything, tried {url!r}")

    monkeypatch.setattr(category_fetch, "_fetch", _boom)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/category-porn", "||porn.example.com^\n", timeout=5.0
    )

    assert result == "||porn.example.com^\n"


def test_resolve_includes_follows_a_single_include(monkeypatch):
    def fake_fetch(url, timeout=None):
        assert url == "https://example.invalid/data/sibling"
        return "||real.example.com^\n"

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/category-games", "include:sibling\n", timeout=5.0
    )

    assert "real.example.com" in result


def test_resolve_includes_follows_nested_includes_recursively(monkeypatch):
    files = {
        "https://example.invalid/data/a": "include:b\n",
        "https://example.invalid/data/b": "include:c\n",
        "https://example.invalid/data/c": "||deeply.nested.example^\n",
    }

    def fake_fetch(url, timeout=None):
        return files[url]

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/top", "include:a\n", timeout=5.0
    )

    assert "deeply.nested.example" in result


def test_resolve_includes_takes_only_the_lines_an_include_tags_ask_for(monkeypatch):
    """v2fly include lines can carry the same trailing ' @attribute'
    tags a domain line can (e.g. 'include:geolocation-cn @cn'): the tag
    is not part of the fetched filename, and it limits what the include
    pulls in to lines carrying every tag (internal #463)."""
    def fake_fetch(url, timeout=None):
        assert url == "https://example.invalid/data/geolocation-cn", url
        return "both.example.com @cn @ads\nonly-cn.example.com @cn\nuntagged.example.com\n"

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/top", "include:geolocation-cn @cn @ads\n", timeout=5.0
    )

    assert set(category_fetch.parse_hostlist(result)) == {"both.example.com"}


def test_resolve_includes_leaves_out_the_lines_a_minus_tag_refuses(monkeypatch):
    monkeypatch.setattr(
        category_fetch, "_fetch",
        lambda url, timeout=None: "cn.example.com @cn\nglobal.example.com\nads.example.com @ads\n",
    )

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/top", "include:google @-cn\n", timeout=5.0
    )

    assert set(category_fetch.parse_hostlist(result)) == {"global.example.com", "ads.example.com"}


def test_resolve_includes_never_refetches_a_cycle(monkeypatch):
    """A includes B, B includes A right back -- must terminate, not
    infinitely recurse or double-fetch."""
    calls = []
    files = {
        "https://example.invalid/data/a": "include:b\n||a.example^\n",
        "https://example.invalid/data/b": "include:a\n||b.example^\n",
    }

    def fake_fetch(url, timeout=None):
        calls.append(url)
        return files[url]

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/a", files["https://example.invalid/data/a"], timeout=5.0
    )

    assert calls == ["https://example.invalid/data/b"], "b must be fetched once, a must never be re-fetched"
    assert "a.example" in result and "b.example" in result


def test_resolve_includes_skips_an_unreachable_include_and_keeps_the_rest(monkeypatch):
    def fake_fetch(url, timeout=None):
        if "broken" in url:
            raise category_fetch.CategoryFetchError("simulated failure")
        return "||still.works.example^\n"

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    result = category_fetch._resolve_includes(
        "https://example.invalid/data/top", "include:broken\ninclude:good\n", timeout=5.0
    )

    assert "still.works.example" in result


def test_resolve_includes_stops_at_the_file_cap(monkeypatch):
    """A pathological/hostile include graph (or a simple off-by-one in a
    legitimate one) must not fetch forever -- this is an unattended
    background job fetching admin-supplied URLs with no further checks."""
    monkeypatch.setattr(category_fetch, "MAX_INCLUDED_FILES", 3)
    fetch_count = [0]

    def fake_fetch(url, timeout=None):
        fetch_count[0] += 1
        n = int(url.rsplit("/", 1)[-1])
        return f"include:{n + 1}\n"

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)

    category_fetch._resolve_includes("https://example.invalid/data/0", "include:1\n", timeout=5.0)

    assert fetch_count[0] <= 3


def _numbered_includes(monkeypatch, on_fetch=lambda: None):
    """A list of three files, each answering one domain of its own."""
    def fake_fetch(url, timeout=None):
        on_fetch()
        name = url.rsplit("/", 1)[-1]
        return "include:1\ninclude:2\ninclude:3\n" if name == "top" else f"||n{name}.example^\n"

    monkeypatch.setattr(category_fetch, "_fetch", fake_fetch)


@pytest.mark.parametrize("limit, value, reason", [
    ("MAX_INCLUDED_FILES", 3, "3: more than 3 files"),
    ("MAX_TOTAL_INCLUDE_BYTES", 40, "2: more than 40 bytes"),
    ("MAX_INCLUDE_SECONDS", 0.0, "1: more than 0 seconds"),
])
def test_a_list_cut_short_by_a_limit_never_replaces_a_complete_one(monkeypatch, conn, limit, value, reason):
    category = _insert_category(conn, "Gaming", "https://example.invalid/data/top")
    _numbered_includes(monkeypatch)
    assert category_fetch.fetch_and_sync_category(conn, category) == 3

    monkeypatch.setattr(category_fetch, limit, value)
    with pytest.raises(category_fetch.CategoryFetchError, match=re.escape(reason)):
        category_fetch.fetch_and_sync_category(conn, category)

    assert conn.execute(
        "SELECT COUNT(*) FROM category_domains WHERE category_id = ?", (category["id"],)
    ).fetchone()[0] == 3


def test_a_limit_ends_the_whole_chain_and_is_reported_once(monkeypatch):
    monkeypatch.setattr(category_fetch, "MAX_INCLUDED_FILES", 3)
    monkeypatch.setattr(category_fetch, "_fetch", lambda url, timeout=None: "include:c\ninclude:d\n")
    failed: list[str] = []
    category_fetch._resolve_includes(
        "https://example.invalid/data/top", "include:a\ninclude:b\n", timeout=5.0, failed=failed)
    assert failed == ["d: more than 3 files"]


def test_includes_stop_once_they_took_too_long_together(monkeypatch):
    clock = _Clock()

    def on_fetch():
        clock.now += 400.0

    _numbered_includes(monkeypatch, on_fetch)
    failed: list[str] = []
    chain = category_fetch._IncludeChain("https://example.invalid/data/top", 5.0, failed, clock)
    merged = chain.merged("https://example.invalid/data/top", "include:1\ninclude:2\ninclude:3\n")
    assert "n2.example" in merged and "n3.example" not in merged
    assert failed == ["3: more than 600 seconds"]


def test_an_unexpected_error_in_one_list_doesnt_stop_the_ones_after_it(monkeypatch, conn):
    odd = _insert_category(conn, "Adult", "https://example.invalid/odd.txt")
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")

    def fake_open(request, timeout=None):
        if "odd" in request.full_url:
            raise RecursionError("too deep")
        return FakeResponse(b"||bet.example.com^\n")

    monkeypatch.setattr(category_fetch._OPENER, "open", fake_open)
    result = category_fetch.sync_categories(conn)
    assert result.synced == {"Gambling": 1}
    assert result.failed == {odd["id"]: ("Adult", "unexpected error: RecursionError('too deep')")}


def test_a_database_error_still_ends_the_pass(monkeypatch, conn):
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")

    def locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(category_fetch, "fetch_and_sync_category", locked)
    with pytest.raises(sqlite3.OperationalError):
        category_fetch.sync_categories(conn)


def test_a_host_name_that_cant_be_encoded_fails_only_its_own_fetch(monkeypatch):
    def unencodable(request, timeout=None):
        raise UnicodeError("label empty or too long")

    monkeypatch.setattr(category_fetch._OPENER, "open", unencodable)
    with pytest.raises(category_fetch.CategoryFetchError, match="label empty"):
        category_fetch._fetch("https://a..example/list.txt")


def test_fetch_and_sync_category_resolves_v2fly_style_includes_end_to_end(monkeypatch, conn):
    """The real gap this closes: a v2fly *category* file (e.g.
    data/category-games) is entirely include: lines with zero literal
    domains of its own -- fetching it directly used to silently produce
    zero domains."""
    category = _insert_category(conn, "Gaming", "https://example.invalid/data/category-games")

    def fake_open(request, timeout=None):
        url = request.full_url
        if url == "https://example.invalid/data/category-games":
            return FakeResponse(b"include:category-games-!cn\n")
        if url == "https://example.invalid/data/category-games-!cn":
            return FakeResponse(b"||steampowered.com^\n||epicgames.com^\n")
        raise AssertionError(f"unexpected fetch: {url}")

    monkeypatch.setattr(category_fetch._OPENER, "open", fake_open)

    count = category_fetch.fetch_and_sync_category(conn, category)

    assert count == 2
    patterns = {r["pattern"] for r in conn.execute(
        "SELECT pattern FROM category_domains WHERE category_id = ?", (category["id"],)
    )}
    assert patterns == {r"steampowered\.com", r"epicgames\.com"}


def test_sync_categories_skips_a_failing_one_and_still_syncs_the_rest(monkeypatch, conn):
    good = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    _insert_category(conn, "Broken", "https://example.invalid/broken.txt")
    _insert_category(conn, "AI")  # no subscription_url -- excluded from the query entirely

    def fake_open(request, timeout=None):
        if "broken" in request.full_url:
            raise category_fetch.URLError("connection refused")
        return FakeResponse(b"||bet.example.com^\n")

    monkeypatch.setattr(category_fetch._OPENER, "open", fake_open)

    results = category_fetch.sync_categories(conn)

    assert results.synced == {"Gambling": 1}
    assert conn.execute(
        "SELECT COUNT(*) AS c FROM category_domains WHERE category_id = ?", (good["id"],)
    ).fetchone()["c"] == 1


def test_fetch_and_sync_category_repopulates_when_rows_are_gone_but_the_hash_matches(monkeypatch, conn):
    """internal #52: backup restore and a subscription-URL change delete the
    subscription rows but keep last_subscription_hash. An identical list
    must still be re-inserted, or the category stays empty indefinitely."""
    category = _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    monkeypatch.setattr(
        category_fetch._OPENER, "open",
        lambda request, timeout=None: FakeResponse(b"||bet.example.com^\n||wager.example.org^\n"),
    )
    category_fetch.fetch_and_sync_category(conn, category)
    conn.execute("DELETE FROM category_domains WHERE category_id = ?", (category["id"],))
    conn.commit()
    category = conn.execute("SELECT * FROM categories WHERE id = ?", (category["id"],)).fetchone()

    category_fetch.fetch_and_sync_category(conn, category)

    assert conn.execute(
        "SELECT COUNT(*) FROM category_domains WHERE category_id = ? AND source = 'subscription'", (category["id"],)
    ).fetchone()[0] == 2


@pytest.mark.parametrize("module_name, call, error_name", [
    ("category_fetch", lambda m: m._fetch("https://example.invalid/list.txt"), "CategoryFetchError"),
    ("cr_api", lambda m: m._read_json(m.Request("https://example.invalid/x"), 5), "ResolutionError"),
])
def test_a_mid_read_network_error_becomes_the_modules_own_error(monkeypatch, module_name, call, error_name):
    """internal #101: a connection reset during read() escaped as a raw exception,
    skipping each caller's fail-closed handling (e.g. series_resolve's
    allow_stale fallback)."""
    import importlib

    module = importlib.import_module(module_name)

    class _Resetting:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, *a):
            raise ConnectionResetError("reset by peer")

    monkeypatch.setattr(module._OPENER, "open", lambda *a, **k: _Resetting())
    with pytest.raises(getattr(module, error_name)):
        call(module)


def test_a_redirect_to_a_private_address_is_refused():
    """internal #102: redirects were followed without re-applying the
    private-host check the stored URL gets."""
    import io
    from urllib.request import Request

    handler = category_fetch._PublicOnlyRedirects()
    req = Request("https://lists.example/list.txt")
    for target in ("http://192.168.1.1/admin", "http://127.0.0.1:3000/", "http://localhost/", "file:///etc/passwd"):
        with pytest.raises(Exception, match="refusing redirect"):
            handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, target)
    assert handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "https://mirror.example/list.txt") is not None


# ---- Downloading again after a restore, and reporting failures (internal #356) ----

def _serve(monkeypatch, broken: set[str]):
    """Every list answers one domain, except the URLs containing a name in `broken`."""
    fetched = []

    def fake_open(request, timeout=None):
        fetched.append(request.full_url)
        if any(name in request.full_url for name in broken):
            raise category_fetch.URLError("connection refused")
        return FakeResponse(b"||bet.example.com^\n")

    monkeypatch.setattr(category_fetch._OPENER, "open", fake_open)
    return fetched


def test_sync_categories_records_each_failed_list_by_id_and_can_retry_only_those(monkeypatch, conn):
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    broken = _insert_category(conn, "Broken", "https://example.invalid/broken.txt")
    _serve(monkeypatch, {"broken"})
    result = category_fetch.sync_categories(conn)
    assert result.synced == {"Gambling": 1}
    assert result.failed == {broken["id"]: ("Broken", "could not reach https://example.invalid/broken.txt: "
                                                      "connection refused")}
    assert result.failure_message().startswith("1 category list could not be downloaded: Broken (could not reach")

    fetched = _serve(monkeypatch, set())
    retried = category_fetch.sync_categories(conn, {broken["id"]})
    assert retried.synced == {"Broken": 1} and not retried.failed
    assert fetched == ["https://example.invalid/broken.txt"]


def test_a_request_is_pending_until_a_full_pass_that_read_it_answers_it(conn):
    assert category_fetch.sync_pending(conn) is None
    category_fetch.request_sync(conn)
    requested = category_fetch.sync_pending(conn)
    assert requested is not None
    category_fetch.answer_request(conn, requested)
    assert category_fetch.sync_pending(conn) is None
    db.set_setting(conn, category_fetch.RUN_NOW_SETTING, "2099-01-01T00:00:00Z")
    assert category_fetch.sync_pending(conn) == "2099-01-01T00:00:00Z"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_schedule_runs_at_once_then_daily_and_at_each_new_request():
    clock = _Clock()
    schedule = category_fetch.FetchSchedule(86400.0, "old", clock=clock)
    assert schedule.due("old") == "all"
    schedule.finished("all", "old", set())
    clock.now += 3600
    assert schedule.due("old") is None
    assert schedule.due("restore") == "all"
    schedule.finished("all", "restore", set())
    clock.now += 86400
    assert schedule.due("restore") == "all"


def test_the_schedule_retries_only_failed_lists_backing_off_up_to_the_interval():
    clock = _Clock()
    schedule = category_fetch.FetchSchedule(7200.0, "", clock=clock, retry_seconds=900.0)
    schedule.finished("all", "", {3, 4})
    clock.now += 899
    assert schedule.due("") is None
    clock.now += 1
    assert schedule.due("") == "failed" and schedule.failed_ids == {3, 4}
    schedule.finished("failed", "", {4})
    assert schedule.failed_ids == {4}
    clock.now += 1799
    assert schedule.due("") is None
    clock.now += 1
    assert schedule.due("") == "failed"
    schedule.finished("failed", "", {4})
    clock.now += 3599
    assert schedule.due("") is None
    clock.now += 1
    assert schedule.due("") == "failed"
    schedule.finished("failed", "", {4})
    # 7200 s next, capped by the interval: the full pass comes first.
    clock.now = 1000.0 + 7200
    assert schedule.due("") == "all"
    schedule.finished("all", "", set())
    clock.now += 7199
    assert schedule.due("") is None


def test_a_pass_that_crashed_is_tried_again_after_the_retry_wait_not_every_minute():
    clock = _Clock()
    schedule = category_fetch.FetchSchedule(86400.0, "", clock=clock, retry_seconds=900.0)
    schedule.crashed("all", "restore")
    clock.now += 60
    assert schedule.due("restore") is None
    clock.now += 840
    assert schedule.due("restore") == "all"


def test_the_schedule_refuses_a_non_positive_interval():
    with pytest.raises(ValueError):
        category_fetch.FetchSchedule(0, "")


class _FakePeriodicTask:
    """Hands back the loop's cycle instead of starting a thread: `task()`
    runs one check on a connection of its own, as the real loop does."""

    def __init__(self, interval, sync, on_error):
        import periodic

        connection = periodic.ThreadConnection()
        self.interval, self.on_error = interval, on_error
        self.task = lambda: sync(connection.get())

    @classmethod
    def with_connection(cls, interval, sync, *, thread_name, on_error=None):
        return cls(interval, sync, on_error)


def _loop(monkeypatch, interval=86400.0):
    monkeypatch.setattr(category_fetch, "PeriodicTask", _FakePeriodicTask)
    successes = []
    loop = category_fetch.run_loop(interval, on_success=lambda: successes.append(True))
    return loop, successes


def test_the_loop_checks_every_minute_and_never_waits_longer_than_its_interval(monkeypatch, conn):
    assert _loop(monkeypatch)[0].interval == 60.0
    assert _loop(monkeypatch, interval=5.0)[0].interval == 5.0


def test_the_loop_reports_failed_lists_after_trying_every_list(monkeypatch, conn):
    """A failed list used to be logged and skipped, so nothing showed in
    Events and a list a restore emptied stayed empty silently."""
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    _insert_category(conn, "Broken", "https://example.invalid/broken.txt")
    _serve(monkeypatch, {"broken"})
    loop, successes = _loop(monkeypatch)
    with pytest.raises(category_fetch.CategoryFetchError, match="Broken"):
        loop.task()
    assert conn.execute("SELECT COUNT(*) FROM category_domains").fetchone()[0] == 1
    assert successes == []


def test_the_loop_answers_a_restores_request_at_its_next_check_and_reports_success_only_after_a_pass(
        monkeypatch, conn):
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    fetched = _serve(monkeypatch, set())
    loop, successes = _loop(monkeypatch)
    loop.task()
    assert successes == [True] and len(fetched) == 1
    loop.task()  # nothing due: no download, and no success that would read as a recovery
    assert successes == [True] and len(fetched) == 1

    conn.execute("DELETE FROM category_domains")
    category_fetch.request_sync(conn)
    conn.commit()
    assert category_fetch.sync_pending(conn) is not None
    loop.task()
    assert len(fetched) == 2 and successes == [True, True]
    assert category_fetch.sync_pending(conn) is None
    assert conn.execute("SELECT COUNT(*) FROM category_domains").fetchone()[0] == 1


def test_the_loop_backs_off_after_a_pass_that_crashed(monkeypatch, conn):
    _insert_category(conn, "Gambling", "https://example.invalid/gambling.txt")
    loop, successes = _loop(monkeypatch)

    def locked(*args, **kwargs):
        raise category_fetch.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(category_fetch, "sync_categories", locked)
    with pytest.raises(category_fetch.sqlite3.OperationalError):
        loop.task()
    loop.task()  # the next check, a minute later: not due again yet
    assert successes == []


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://127.1/list.txt", "http://192.168.1.200/admin"],
                         ids=["file", "short-loopback", "lan"])
def test_a_private_or_non_http_address_is_never_opened(monkeypatch, url):
    """internal #463: a restored address or an include line reached the opener
    without the check the saved URL gets."""
    monkeypatch.setattr(category_fetch._OPENER, "open", lambda *a, **k: pytest.fail("opened"))
    with pytest.raises(category_fetch.CategoryFetchError, match="refusing"):
        category_fetch._fetch(url)


def test_an_include_that_names_a_private_host_is_skipped(monkeypatch):
    """A list at a site's root builds its includes from the bare scheme,
    so `include:127.1` became http://127.1."""
    opened = []

    def fake_open(request, timeout=None):
        opened.append(request.full_url)
        return FakeResponse(b"top.example\n")

    monkeypatch.setattr(category_fetch._OPENER, "open", fake_open)
    merged = category_fetch._resolve_includes("http://lists.example", "include:127.1\n", timeout=1.0)
    assert opened == [] and merged == "include:127.1\n"


# ---- a bad download never replaces a working list (internal #463) ----

def _subscription_patterns(conn, category_id):
    return [row["pattern"] for row in conn.execute(
        "SELECT pattern FROM category_domains WHERE category_id = ? AND source = 'subscription' ORDER BY pattern",
        (category_id,),
    )]


def _serve_once(monkeypatch, body: bytes):
    monkeypatch.setattr(category_fetch._OPENER, "open", lambda request, timeout=None: FakeResponse(body))


@pytest.mark.parametrize("body", [b"", b"<html><body>Service unavailable</body></html>\n"], ids=["empty", "error-page"])
def test_an_answer_with_no_domains_keeps_the_last_download(monkeypatch, conn, body):
    category = _insert_category(conn, "Adult", "https://example.invalid/adult.txt")
    _serve_once(monkeypatch, b"||adult.example^\n")
    category_fetch.fetch_and_sync_category(conn, category)

    _serve_once(monkeypatch, body)
    category = conn.execute("SELECT * FROM categories WHERE id = ?", (category["id"],)).fetchone()
    with pytest.raises(category_fetch.CategoryFetchError, match="no domains"):
        category_fetch.fetch_and_sync_category(conn, category)
    assert _subscription_patterns(conn, category["id"]) == [r"adult\.example"]


def test_a_list_missing_an_include_keeps_the_last_download_but_a_new_category_takes_it(monkeypatch, conn):
    def serve(request, timeout=None):
        if request.full_url.endswith("/missing"):
            raise category_fetch.URLError("connection refused")
        return FakeResponse(b"top.example\ninclude:missing\n")

    fresh = _insert_category(conn, "Games", "https://lists.example/data/games")
    monkeypatch.setattr(category_fetch._OPENER, "open", serve)
    category_fetch.fetch_and_sync_category(conn, fresh)
    assert _subscription_patterns(conn, fresh["id"]) == [r"top\.example"]

    working = _insert_category(conn, "AI", "https://lists.example/data/ai")
    _serve_once(monkeypatch, b"one.example\ntwo.example\n")
    category_fetch.fetch_and_sync_category(conn, working)
    monkeypatch.setattr(category_fetch._OPENER, "open", serve)
    working = conn.execute("SELECT * FROM categories WHERE id = ?", (working["id"],)).fetchone()
    with pytest.raises(category_fetch.CategoryFetchError, match="missing"):
        category_fetch.fetch_and_sync_category(conn, working)
    assert _subscription_patterns(conn, working["id"]) == [r"one\.example", r"two\.example"]
