"""controller/filter_lists_sync.py: fetching, compiling and storing the household's filter lists, and when."""
from __future__ import annotations

import json
import os

import pytest

import category_fetch
import db
import filter_lists_sync
import hashed_set
from hashed_set_reader import HashedSetReader
from filter_lists import RUN_NOW_SETTING, SOURCE_LINES_PER_ENTRY, FilterListFiles, RuleLine

URL = "https://lists.example/ads.txt"
MORE = "https://lists.example/more.txt"
TEXT = "\n".join([
    "! Title: Test list",
    "||ads.example^",
    "@@||ok.ads.example^",
    "||tracker.example^$important",
    "0.0.0.0 exact.example",
    r"/^promo[0-9]+\.example$/",
    "||203.0.113.7^",
    "||x.example^$third-party",
])


class FakeFetch:
    """category_fetch._fetch's shape: the text for a URL, or the CategoryFetchError stored for it."""

    def __init__(self, texts: dict) -> None:
        self.texts = texts
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        text = self.texts[url]
        if isinstance(text, Exception):
            raise text
        return text


def _add(conn, name="Ads", url=URL, rules_text=None, allowlist=0):
    return conn.execute(
        "INSERT INTO filter_lists (name, url, rules_text, allowlist, created_at) VALUES (?, ?, ?, ?, ?)",
        (name, url, rules_text, allowlist, db.now_iso()),
    ).lastrowid


def _row(conn, list_id):
    return conn.execute("SELECT * FROM filter_lists WHERE id = ?", (list_id,)).fetchone()


def _sync(conn, tmp_path, texts=None):
    files = FilterListFiles(str(tmp_path))
    return filter_lists_sync.FilterListSync(conn, files, FakeFetch(texts or {URL: TEXT})), files


def test_a_list_is_compiled_into_its_two_files_and_its_row_records_the_counts(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)

    assert sync.run_once() == {"Ads": 6}

    row = _row(conn, list_id)
    assert (row["rule_count"], row["skipped_count"], row["last_error"]) == (6, 1, None)
    assert (json.loads(row["skipped_by"]), row["excluded_count"]) == ({"page_context": 1}, 0)
    assert row["last_synced_at"] and row["last_hash"]
    assert files.version(list_id) == row["rules_version"] > 0
    reader = HashedSetReader(files.set_path(list_id))
    assert reader.flags_for("ads.example") == [0]
    assert reader.flags_for("ok.ads.example") == [hashed_set.FLAG_ALLOW]
    assert reader.flags_for("tracker.example") == [hashed_set.FLAG_IMPORTANT]
    assert reader.flags_for("exact.example") == [hashed_set.FLAG_EXACT]
    assert files.rules(list_id) == [
        RuleLine(False, False, "R", r"(?i)^promo[0-9]+\.example$"),
        RuleLine(False, False, "I", "203.0.113.7"),
    ]


@pytest.mark.parametrize("pattern", [
    r"/^ad(?!min)[a-z]+\.example$/",       # lookahead
    r"/(?<=x)ads\.example$/",              # lookbehind
    r"/^(a)\1\.example$/",                 # backreference
    r"/^(?P<n>ads)\.example$/",            # Python's named group
])
def test_a_regex_the_plugin_cannot_build_is_counted_as_skipped_not_compiled(pattern):
    compiled = filter_lists_sync.CompiledList.of(f"||ok.example^\n{pattern}\n", allowlist=False)
    assert (compiled.rules, compiled.rule_count, compiled.skipped) == ((), 1, 1)
    assert compiled.skipped_by.as_dict() == {"engine_regex": 1}


def test_unchanged_rules_keep_their_version_and_files_when_only_comments_change(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    version = _row(conn, list_id)["rules_version"]
    paths = (files.set_path(list_id), files.rules_path(list_id), files.source_path(list_id))
    before = [os.stat(path).st_mtime_ns for path in paths]

    sync._fetch.texts[URL] = TEXT.replace("Test list", "Test list, rebuilt") + "\n! Last modified: today"
    sync.run_once()

    assert _row(conn, list_id)["rules_version"] == version
    assert [os.stat(path).st_mtime_ns for path in paths] == before


def test_changed_rules_get_a_new_version_in_both_files(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    version = _row(conn, list_id)["rules_version"]

    sync._fetch.texts[URL] = TEXT + "\n||more.example^"
    sync.run_once()

    row = _row(conn, list_id)
    assert row["rules_version"] != version
    assert files.version(list_id) == files.source_version(list_id) == row["rules_version"]
    assert row["rule_count"] == 7


def test_a_fetch_failure_stays_on_its_row_the_old_files_stay_and_the_others_update(conn, tmp_path):
    broken = _add(conn, "Broken", "https://lists.example/broken.txt")
    _add(conn, "Working")
    sync, files = _sync(conn, tmp_path, {"https://lists.example/broken.txt": TEXT, URL: TEXT})
    sync.run_once()
    version = files.version(broken)

    sync._fetch.texts["https://lists.example/broken.txt"] = category_fetch.CategoryFetchError(
        "HTTP 503 fetching https://lists.example/broken.txt")

    assert sync.run_once() == {"Working": 6}
    assert _row(conn, broken)["last_error"] == "HTTP 503 fetching https://lists.example/broken.txt"
    assert files.version(broken) == version == _row(conn, broken)["rules_version"]


def test_an_unexpected_error_in_one_list_stays_on_its_row_too(conn, tmp_path):
    broken = _add(conn, "Broken", "https://lists.example/broken.txt")
    _add(conn, "Working")
    sync, files = _sync(conn, tmp_path, {"https://lists.example/broken.txt": TEXT, URL: TEXT})
    sync.run_once()
    version = files.version(broken)

    sync._fetch.texts["https://lists.example/broken.txt"] = RecursionError("too deep")

    assert sync.run_once() == {"Working": 6}
    assert _row(conn, broken)["last_error"] == (
        "unexpected error: RecursionError('too deep'); the last update stays in force")
    assert files.version(broken) == version


def test_a_local_list_is_read_from_rules_text_and_never_fetched(conn, tmp_path):
    list_id = _add(conn, "Mine", url=None, rules_text="||mine.example^")
    sync, _files = _sync(conn, tmp_path, {})

    sync.run_once()

    assert sync._fetch.urls == []
    assert _row(conn, list_id)["rule_count"] == 1


def test_files_of_disabled_and_deleted_lists_are_removed_with_crash_leftovers(conn, tmp_path):
    kept = _add(conn, "Kept", url=None, rules_text="||a.example^")
    off = _add(conn, "Off", url=None, rules_text="||b.example^")
    sync, files = _sync(conn, tmp_path, {})
    sync.run_once()
    (tmp_path / "sets" / "filterlist-99.rules.tmp").write_text("left by a crash", encoding="utf-8")

    conn.execute("UPDATE filter_lists SET enabled = 0 WHERE id = ?", (off,))
    sync.run_once()

    assert files.list_ids() == {kept}
    assert sorted(path.name for path in (tmp_path / "sets").iterdir()) == [
        f"filterlist-{kept}.hset", f"filterlist-{kept}.rules", f"filterlist-{kept}.source.gz",
    ]


def test_an_exception_list_makes_every_rule_an_exception(conn, tmp_path):
    list_id = _add(conn, "Unbreak", url=None, rules_text="||ads.example^\n0.0.0.0 exact.example", allowlist=1)
    sync, files = _sync(conn, tmp_path, {})

    sync.run_once()

    reader = HashedSetReader(files.set_path(list_id))
    assert reader.flags_for("ads.example") == [hashed_set.FLAG_ALLOW]
    assert reader.flags_for("exact.example") == [hashed_set.FLAG_EXACT | hashed_set.FLAG_ALLOW]


def test_files_lost_since_the_last_update_are_written_again_under_a_new_version(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    version = _row(conn, list_id)["rules_version"]

    os.remove(files.rules_path(list_id))
    sync.run_once()

    assert files.version(list_id) == _row(conn, list_id)["rules_version"] != version


def test_the_schedule_runs_first_then_after_the_interval_and_once_per_new_request():
    now = [1000.0]
    schedule = filter_lists_sync.SyncSchedule(86400.0, "2026-10-01T00:00:00Z", clock=lambda: now[0])

    assert schedule.due("2026-10-01T00:00:00Z")
    schedule.ran("2026-10-01T00:00:00Z")
    now[0] += 3600
    assert not schedule.due("2026-10-01T00:00:00Z")
    assert schedule.due("2026-10-07T12:00:00Z")
    schedule.ran("2026-10-07T12:00:00Z")
    assert not schedule.due("2026-10-07T12:00:00Z")
    now[0] += 86400
    assert schedule.due("2026-10-07T12:00:00Z")
    with pytest.raises(ValueError):
        filter_lists_sync.SyncSchedule(0, "")


def test_run_loop_updates_the_lists_at_start_and_again_after_update_now(conn, tmp_path, monkeypatch, wait_until):
    monkeypatch.setattr(filter_lists_sync, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(category_fetch, "_fetch", lambda url, timeout=None: "{}")  # the services' catalog
    list_id = _add(conn, "Mine", url=None, rules_text="||a.example^")
    files = FilterListFiles(str(tmp_path))

    task = filter_lists_sync.run_loop(86400.0, str(tmp_path))
    try:
        assert wait_until(lambda: files.version(list_id) is not None)
        first = files.version(list_id)

        conn.execute("UPDATE filter_lists SET rules_text = '||b.example^' WHERE id = ?", (list_id,))
        db.set_setting(conn, RUN_NOW_SETTING, "2026-10-07T12:00:00Z")
        assert wait_until(lambda: files.version(list_id) not in (None, first))
    finally:
        task.stop()


def test_an_empty_or_garbled_answer_keeps_the_last_files_and_says_so(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    before = _row(conn, list_id)

    sync._fetch.texts[URL] = "<html><body>Service unavailable</body></html>"
    assert sync.run_once() == {}

    row = _row(conn, list_id)
    assert (row["rules_version"], row["rule_count"]) == (before["rules_version"], 6)
    assert files.version(list_id) == before["rules_version"]
    assert "returned no rules" in row["last_error"]


def test_a_disabled_lists_files_stay_while_the_policy_on_disk_still_names_it(conn, tmp_path):
    off = _add(conn, "Off", url=None, rules_text="||b.example^")
    sync, files = _sync(conn, tmp_path, {})
    sync.run_once()
    (tmp_path / "policy.json").write_text(json.dumps({"filter_lists": [{"id": off, "name": "Off", "version": 1}]}),
                                          encoding="utf-8")
    conn.execute("UPDATE filter_lists SET enabled = 0 WHERE id = ?", (off,))

    sync.run_once()
    assert files.list_ids() == {off}

    (tmp_path / "policy.json").write_text(json.dumps({"filter_lists": []}), encoding="utf-8")
    sync.run_once()
    assert files.list_ids() == set()


def test_after_a_failed_update_the_next_try_waits_unless_update_now_is_pressed():
    now = [1000.0]
    schedule = filter_lists_sync.SyncSchedule(86400.0, "", clock=lambda: now[0])

    schedule.failed("")
    now[0] += 60
    assert not schedule.due("")
    assert schedule.due("2026-10-07T12:00:00Z")
    now[0] += filter_lists_sync.RETRY_SECONDS
    assert schedule.due("")
    schedule.ran("")
    assert not schedule.due("")


def test_each_entry_and_rules_line_records_the_lines_it_came_from():
    text = "\n".join(["||ads.example^", r"/(?=x)ads/", "/ads[0-9]/", "0.0.0.0 ads.example", "||ads.example^"])

    origins = filter_lists_sync.CompiledList.of(text, allowlist=False).origins

    assert origins.entries == (("ads.example", 0, (1, 5)), ("ads.example", hashed_set.FLAG_EXACT, (4,)))
    assert origins.rules == (3,)


def test_an_entry_listed_many_times_keeps_its_first_lines():
    text = "\n".join(["||ads.example^"] * (SOURCE_LINES_PER_ENTRY + 2))

    origins = filter_lists_sync.CompiledList.of(text, allowlist=False).origins

    assert origins.entries == (("ads.example", 0, tuple(range(1, SOURCE_LINES_PER_ENTRY + 1))),)


def test_the_lists_text_is_kept_under_its_version_with_each_rules_line(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)

    sync.run_once()

    version = _row(conn, list_id)["rules_version"]
    found = files.source_lines(list_id, version, [("tracker.example", hashed_set.FLAG_IMPORTANT)], [2, 3])
    assert found.entries == {("tracker.example", hashed_set.FLAG_IMPORTANT): (4,)}
    assert found.rules == {2: 6, 3: 7}
    assert found.text == {4: "||tracker.example^$important", 6: r"/^promo[0-9]+\.example$/", 7: "||203.0.113.7^"}


def test_a_list_compiled_before_its_text_was_kept_gets_it_without_a_new_version(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    version = _row(conn, list_id)["rules_version"]
    os.remove(files.source_path(list_id))

    sync.run_once()

    assert _row(conn, list_id)["rules_version"] == version
    assert files.source_version(list_id) == version


def test_a_text_that_cant_be_kept_still_updates_the_list(conn, tmp_path, monkeypatch, caplog):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)

    def refuse(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(files, "write_source", refuse)
    sync.run_once()

    row = _row(conn, list_id)
    assert files.version(list_id) == row["rules_version"] > 0
    assert row["last_error"] is None
    assert "its text wasn't kept: disk full" in caplog.text


def test_a_lists_includes_are_compiled_with_it_and_a_change_in_one_gives_a_new_version(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path, {URL: TEXT + "\n!#include more.txt", MORE: "||more.example^"})

    assert sync.run_once() == {"Ads": 7}
    version = _row(conn, list_id)["rules_version"]
    assert HashedSetReader(files.set_path(list_id)).flags_for("more.example") == [0]

    sync._fetch.texts[MORE] = "||more.example^\n||other.example^"
    sync.run_once()

    row = _row(conn, list_id)
    assert (row["rule_count"], files.version(list_id)) == (8, row["rules_version"])
    assert row["rules_version"] != version


@pytest.mark.parametrize("include, error", [
    ("!#include more.txt", "HTTP 503 fetching https://lists.example/more.txt"),  # the include can't be fetched
    ("!#include ../more.txt", "isn't a path in the list's own directory"),
    ("!#include ads.txt", "includes a file that includes it"),
])
def test_an_include_that_fails_keeps_the_previous_files_and_records_why(conn, tmp_path, include, error):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path)
    sync.run_once()
    version = files.version(list_id)

    sync._fetch.texts[URL] = TEXT + "\n" + include
    sync._fetch.texts[MORE] = category_fetch.CategoryFetchError("HTTP 503 fetching https://lists.example/more.txt")

    assert sync.run_once() == {}
    row = _row(conn, list_id)
    assert error in row["last_error"]
    assert files.version(list_id) == version == row["rules_version"]


def test_the_row_records_skips_by_reason_and_the_lines_a_condition_left_out(conn, tmp_path):
    list_id = _add(conn, "Mine", url=None, rules_text="\n".join([
        "||a.example^",
        "example.com##.ad",
        "||b.example^$script",
        "!#if env_mobile",
        "||c.example^",
        "!#endif",
        "!#include more.txt",
    ]))
    sync, _files = _sync(conn, tmp_path, {})

    sync.run_once()

    row = _row(conn, list_id)
    assert (row["rule_count"], row["skipped_count"], row["excluded_count"]) == (1, 3, 1)
    assert json.loads(row["skipped_by"]) == {"cosmetic": 1, "include_local": 1, "resource_type": 1}
    assert sync._fetch.urls == []


def test_the_kept_text_holds_the_includes_in_place_so_a_rules_line_points_at_its_own_line(conn, tmp_path):
    list_id = _add(conn)
    sync, files = _sync(conn, tmp_path, {URL: "||ads.example^\n!#include more.txt\n||last.example^",
                                         MORE: "! More\n||more.example^"})

    sync.run_once()

    version = _row(conn, list_id)["rules_version"]
    found = files.source_lines(list_id, version, [("more.example", 0), ("last.example", 0)], [])
    assert found.entries == {("more.example", 0): (3,), ("last.example", 0): (4,)}
    assert found.text == {3: "||more.example^", 4: "||last.example^"}


def test_rules_with_options_become_keyed_rules_lines(conn, tmp_path):
    list_id = _add(conn, "Mine", url=None, rules_text="\n".join([
        "||plain.example^",
        "||nas.example^$dnsrewrite=192.168.1.60",
        "|v6.example^$dnstype=AAAA",
        "*$denyallow=open.example",
        "||2001:db8::7^",
    ]))
    sync, files = _sync(conn, tmp_path, {})

    sync.run_once()

    assert _row(conn, list_id)["rule_count"] == 5
    assert len(HashedSetReader(files.set_path(list_id))) == 1
    assert [rule.text for rule in files.rules(list_id)] == [
        "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60",
        "B\tE\tv6.example\tdnstype=28",
        "B\tR\t(?i).\tdenyallow=open.example",
        "B\tI\t2001:db8::7",
    ]


def test_a_plain_badfilter_becomes_a_flagged_set_entry(conn, tmp_path):
    list_id = _add(conn, "Mine", url=None, rules_text="@@||other.example^$important,badfilter\n||kept.example^")
    sync, files = _sync(conn, tmp_path, {})

    sync.run_once()

    reader = HashedSetReader(files.set_path(list_id))
    flagged = hashed_set.FLAG_ALLOW | hashed_set.FLAG_IMPORTANT | hashed_set.FLAG_BADFILTER
    assert (reader.flags_for("other.example"), reader.flags_for("kept.example")) == ([flagged], [0])
    assert _row(conn, list_id)["rule_count"] == 2


def test_client_names_resolve_once_per_run_and_an_unknown_one_is_counted(conn, tmp_path, monkeypatch):
    alex = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('alex', 'Alex', 'x', ?)",
        (db.now_iso(),)).lastrowid
    first = _add(conn, "First", url=None, rules_text="||a.example^$client=person:Alex\n||b.example^$client=nobody")
    second = _add(conn, "Second", url=None, rules_text="||c.example^$client=person:alex")
    loads = []
    real_load = filter_lists_sync.ClientDirectory.load
    monkeypatch.setattr(filter_lists_sync.ClientDirectory, "load", lambda c: loads.append(c) or real_load(c))
    sync, files = _sync(conn, tmp_path, {})

    sync.run_once()

    assert len(loads) == 1
    assert [rule.text for rule in files.rules(first)] == [f"B\tS\ta.example\tclient=person:{alex}"]
    assert [rule.text for rule in files.rules(second)] == [f"B\tS\tc.example\tclient=person:{alex}"]
    assert json.loads(_row(conn, first)["skipped_by"]) == {"unknown_client": 1}


def test_a_badfilter_entry_keeps_its_source_lines(conn, tmp_path):
    list_id = _add(conn, "Mine", url=None, rules_text="! Mine\n||gone.example^$badfilter")
    sync, files = _sync(conn, tmp_path, {})

    sync.run_once()

    version = _row(conn, list_id)["rules_version"]
    found = files.source_lines(list_id, version, [("gone.example", hashed_set.FLAG_BADFILTER)], [])
    assert found.text == {2: "||gone.example^$badfilter"}
