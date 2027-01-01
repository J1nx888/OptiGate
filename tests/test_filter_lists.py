"""common/filter_lists.py: the two compiled files of a filter list and their rule lines."""
from __future__ import annotations

import gzip
import os

import pytest

import db
import hashed_set
from filter_lists import (
    REWRITE_SCOPE_SETTING, FilterListFiles, ListSource, RewriteScope, RuleLine, RuleOrigins, SkipCounts,
)


@pytest.mark.parametrize("line", [
    "B\tR\t(?i)^promo[0-9]+\\.example$", "A!\tI\t203.0.113.7", "B!\tR\t(?i)x", "A\tI\t1.2.3.4",
    "B\tI\t2001:db8::7",
    "B\tS\tnas.example\trewrite=NOERROR;A;192.168.1.60",
    "B!\tE\ta.example\tdnstype=~16|~65\tdenyallow=b.a.example\tclient=192.168.1.0/24|person:1|~device:4",
    "A\tS\ta.example\trewrite=\tbadfilter",
])
def test_a_rule_line_round_trips_through_its_text(line):
    assert RuleLine.parse(line).text == line


@pytest.mark.parametrize("kind, value", [
    ("R", "^promo\\.example$"),  # no (?i)
    ("R", "(?i)a\tb"),          # a tab would split the line
    ("I", "1.2.3"),
    ("I", "::ffff:192.0.2.1"),  # IPv4-mapped: written as its IPv4 address
    ("I", "fe80::1%eth0"),      # scoped: no other device reaches it
    ("I", "::102:304"),         # IPv4-compatible: the DNS App writes it ::1.2.3.4
    ("I", "::ffff:0:102:304"),  # IPv4-translated, likewise
    ("I", "fe80::5efe:102:304"),  # ISATAP, likewise
    ("I", "01.2.3.4"),          # not the dotted quad the plugin compares
    ("X", "(?i)a"),
])
def test_a_rule_line_refuses_what_the_plugin_would_refuse(kind, value):
    with pytest.raises(ValueError):
        RuleLine(False, False, kind, value)


@pytest.mark.parametrize("network", [
    "::102:300/120", "::ffff:0:102:300/120", "::ffff:102:300/120", "fe80::5efe:102:300/120",
])
def test_a_rule_line_refuses_a_network_the_dns_app_writes_another_way(network):
    """The plugin refused the whole policy for one such line (internal #823)."""
    with pytest.raises(ValueError):
        RuleLine.parse(f"B\tS\ta.example\tclient={network}")


def test_both_files_are_written_under_one_version_and_the_rules_file_starts_with_its_header(tmp_path):
    files = FilterListFiles(str(tmp_path))

    count = files.write(2, 9, [hashed_set.SetEntry("ads.example").value], [RuleLine(False, False, "I", "203.0.113.7")])

    assert count == 1
    assert hashed_set.SetFileHeader(files.set_path(2)).version() == 9
    assert (tmp_path / "sets" / "filterlist-2.rules").read_bytes() == (
        b"# optigate filter list rules v2 id=2 version=9\nB\tI\t203.0.113.7\n"
    )
    assert files.version(2) == 9
    assert files.rules(2) == [RuleLine(False, False, "I", "203.0.113.7")]


def test_a_list_has_no_version_while_a_file_is_missing_or_the_two_differ(tmp_path):
    files = FilterListFiles(str(tmp_path))
    files.write(2, 9, [], [])
    rules = tmp_path / "sets" / "filterlist-2.rules"

    rules.write_bytes(b"# optigate filter list rules v1 id=2 version=10\n")
    assert files.version(2) is None
    rules.write_bytes(b"# optigate filter list rules v1 id=3 version=9\n")
    assert files.version(2) is None
    rules.unlink()
    assert files.version(2) is None
    assert files.version(4) is None


def test_list_ids_finds_files_and_temp_files_and_remove_deletes_them(tmp_path):
    files = FilterListFiles(str(tmp_path))
    files.write(2, 9, [], [])
    files.write_source(2, 9, ListSource("", RuleOrigins()))
    (tmp_path / "sets" / "filterlist-5.hset.tmp").write_bytes(b"left by a crash")
    (tmp_path / "sets" / "filterlist-6.source.gz").write_bytes(b"left alone")
    (tmp_path / "sets" / "category-3.hset").write_bytes(b"not a filter list")

    assert files.list_ids() == {2, 5, 6}

    files.remove(2)
    files.remove(5)
    files.remove(6)
    assert sorted(path.name for path in (tmp_path / "sets").iterdir()) == ["category-3.hset"]


def test_rules_refuses_another_lists_file(tmp_path):
    files = FilterListFiles(str(tmp_path))
    files.write(2, 9, [], [])
    (tmp_path / "sets" / "filterlist-2.rules").write_bytes(b"# optigate filter list rules v1 id=3 version=9\n")

    with pytest.raises(ValueError):
        files.rules(2)


def test_a_sets_folder_replaced_by_a_link_is_neither_written_nor_emptied(tmp_path):
    if not hasattr(os, "symlink") or os.name != "posix":
        pytest.skip("symbolic links (the production folder is on Linux)")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "filterlist-2.hset").write_bytes(b"not ours")
    dns_dir = tmp_path / "dns"
    dns_dir.mkdir()
    os.symlink(elsewhere, dns_dir / "sets")
    files = FilterListFiles(str(dns_dir))

    with pytest.raises(RuntimeError, match="is a link"):
        files.write(3, 9, [], [])
    with pytest.raises(RuntimeError, match="is a link"):
        files.remove(2)

    assert sorted(path.name for path in elsewhere.iterdir()) == ["filterlist-2.hset"]


SOURCE_TEXT = "\n".join([
    "! Title: list",
    "||ads.example^",
    "/ads[0-9]/",
    "||ads.example^$important",
    "||ads.example^",
    "||203.0.113.7^",
])
SOURCE_ORIGINS = RuleOrigins(entries=(("ads.example", 0, (2, 5)), ("ads.example", 4, (4,))), rules=(3, 6))


def test_the_kept_text_gives_back_the_lines_asked_for_under_its_version(tmp_path):
    files = FilterListFiles(str(tmp_path))

    assert files.write_source(2, 9, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    found = files.source_lines(2, 9, [("ads.example", 0), ("missing.example", 0)], [3])

    assert files.source_version(2) == 9
    assert found.entries == {("ads.example", 0): (2, 5)}
    assert found.rules == {3: 6}
    assert found.text == {2: "||ads.example^", 5: "||ads.example^", 6: "||203.0.113.7^"}


@pytest.mark.parametrize("list_id, version", [(3, 9), (2, 8)])
def test_the_kept_text_of_another_list_or_version_gives_nothing(tmp_path, list_id, version):
    files = FilterListFiles(str(tmp_path))
    files.write_source(2, 9, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    os.replace(files.source_path(2), files.source_path(list_id))

    assert files.source_lines(list_id, version, [("ads.example", 0)], [2]) is None


def test_another_lists_kept_text_has_no_version_for_this_list(tmp_path):
    files = FilterListFiles(str(tmp_path))
    files.write_source(2, 9, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    os.replace(files.source_path(2), files.source_path(3))

    assert files.source_version(3) is None


CUT_OFF = b"# optigate filter list source v1 id=2 version=9 entries=0 rules=1 lines=4\n2\t3\nonly line 1\n"


@pytest.mark.parametrize("damage", [b"not gzip", gzip.compress(CUT_OFF, mtime=0)], ids=["not gzip", "cut off"])
def test_a_damaged_or_cut_off_kept_text_gives_nothing(tmp_path, damage):
    files = FilterListFiles(str(tmp_path))
    files.write_source(2, 9, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    (tmp_path / "sets" / "filterlist-2.source.gz").write_bytes(damage)

    assert files.source_lines(2, 9, [], [2]) is None


def test_a_text_too_long_to_keep_removes_the_kept_one(tmp_path, monkeypatch):
    files = FilterListFiles(str(tmp_path))
    files.write_source(2, 9, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    monkeypatch.setattr("filter_lists.SOURCE_MAX_CHARS", ListSource(SOURCE_TEXT, SOURCE_ORIGINS).size)

    assert files.write_source(2, 10, ListSource(SOURCE_TEXT, SOURCE_ORIGINS))
    assert not files.write_source(2, 11, ListSource(SOURCE_TEXT + "x", SOURCE_ORIGINS))
    assert files.source_version(2) is None


def test_skip_counts_are_stored_as_a_json_object_in_name_order_without_zeros():
    counts = SkipCounts({"url_path": 3, "cosmetic": 40, "page_context": 0})

    assert (counts.text, counts.total) == ('{"cosmetic": 40, "url_path": 3}', 43)
    assert SkipCounts.read(counts.text).as_dict() == {"cosmetic": 40, "url_path": 3}


@pytest.mark.parametrize("text", [None, "", "not json", "null", "[1, 2]", '{"cosmetic": "many"}', '{"cosmetic": true}'])
def test_a_stored_value_that_isnt_such_an_object_reads_as_no_skips(text):
    assert SkipCounts.read(text).as_dict() == {}


def test_skip_counts_refuse_a_count_that_isnt_a_whole_number_of_lines():
    with pytest.raises(ValueError):
        SkipCounts({"cosmetic": -1})


@pytest.mark.parametrize("keys", [
    (("client", "person:1"), ("dnstype", "1")),                 # out of order
    (("dnstype", "1"), ("dnstype", "28")),                      # twice
    (("color", "red"),),                                        # unknown
    (("dnstype", "28|1"),),                                     # not ascending
    (("dnstype", "1|~28"),),                                    # listed and excluded together
    (("denyallow", "B.example"),),                              # not lower case
    (("client", "~device:4|person:1"),),                        # an exclusion before an item
    (("client", "192.168.1.5/24"),),                            # a network not written canonically
    (("ipaddress", "lan"), ("rewrite", "NOERROR;A;192.168.1.60")),
    (("rewrite", ""),),                                         # turns answers off only on an exception
])
def test_a_rule_line_refuses_keys_the_plugin_would_refuse(keys):
    with pytest.raises(ValueError):
        RuleLine(False, False, "S", "a.example", keys)


def test_a_version_1_rules_file_still_reads(tmp_path):
    files = FilterListFiles(str(tmp_path))
    files.write(2, 9, [], [])
    (tmp_path / "sets" / "filterlist-2.rules").write_bytes(b"# optigate filter list rules v1 id=2 version=9\nB\tI\t203.0.113.7\n")

    assert (files.version(2), files.rules(2)) == (9, [RuleLine(False, False, "I", "203.0.113.7")])


@pytest.mark.parametrize("stored, scope", [(None, "own"), ("all", "all"), ("everything", "own")])
def test_the_rewrite_scope_is_own_unless_all_is_stored(conn, stored, scope):
    if stored is not None:
        db.set_setting(conn, REWRITE_SCOPE_SETTING, stored)

    assert RewriteScope.load(conn) == scope
