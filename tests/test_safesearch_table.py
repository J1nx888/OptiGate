"""common/safesearch_table.py and common/data/safesearch.json: the engines SafeSearch covers, their
exact hosts and safe names, and the safesearch_engines choice (docs/features/dns-filtering.md)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import db
import safesearch_table
from safesearch_table import SafeSearchTable

GOOGLE_FILE = safesearch_table.DATA_DIR / "google_supported_domains.txt"


def _engine(hosts=("www.example.com",), cname="safe.example.com", **extra) -> dict:
    return {"label": "Example", "target": {"cname": cname}, "hosts": list(hosts),
            "sources": ["https://example.com/safesearch"], **extra}


def _table_dir(directory: Path, engines: dict, hosts_file_lines: list[str] | None = None) -> Path:
    (directory / "safesearch.json").write_text(json.dumps({"engines": engines}), encoding="utf-8")
    if hosts_file_lines is not None:
        (directory / "hosts.txt").write_text("\n".join(hosts_file_lines) + "\n", encoding="utf-8")
    return directory


def test_the_bundled_table_has_the_four_documented_engines_in_file_order():
    engines = SafeSearchTable().engines()

    assert list(engines) == ["google", "youtube", "bing", "duckduckgo"]
    assert {engine_id: engine["target"] for engine_id, engine in engines.items()} == {
        "google": {"cname": "forcesafesearch.google.com"},
        "youtube": {"cname": "restrictmoderate.youtube.com"},
        "bing": {"cname": "strict.bing.com"},
        "duckduckgo": {"cname": "safe.duckduckgo.com"},
    }
    assert engines["youtube"]["hosts"] == [
        "m.youtube.com", "www.youtube-nocookie.com", "www.youtube.com", "youtube.googleapis.com", "youtubei.googleapis.com"]
    assert engines["bing"]["hosts"] == ["edgeservices.bing.com", "www.bing.com"]
    assert engines["duckduckgo"]["hosts"] == ["duckduckgo.com", "start.duckduckgo.com", "www.duckduckgo.com"]


def test_every_engine_names_the_vendor_documentation_it_comes_from():
    spec = json.loads((safesearch_table.DATA_DIR / "safesearch.json").read_text(encoding="utf-8"))["engines"]

    for engine_id, engine in spec.items():
        assert engine["sources"] and all(source.startswith("https://") for source in engine["sources"]), engine_id


def test_google_hosts_are_the_www_names_of_the_dated_snapshot():
    lines = GOOGLE_FILE.read_text(encoding="utf-8").splitlines()
    entries = [line.strip() for line in lines[1:] if line.strip()]
    hosts = SafeSearchTable().engines()["google"]["hosts"]

    assert re.fullmatch(r"# fetched \d{4}-\d\d-\d\d from https://www\.google\.com/supported_domains", lines[0])
    assert all(re.fullmatch(r"\.google(\.[a-z]+)+", entry) for entry in entries)
    assert hosts == sorted("www" + entry for entry in set(entries))
    assert {"www.google.com", "www.google.co.uk"} <= set(hosts)


def test_every_engine_is_enabled_until_an_admin_chooses(conn):
    assert SafeSearchTable().enabled_engine_ids(conn) == ["google", "youtube", "bing", "duckduckgo"]


def test_a_choice_keeps_file_order_and_ignores_unknown_ids(conn):
    db.set_setting(conn, safesearch_table.ENGINES_SETTING, "duckduckgo,ask,google")

    assert SafeSearchTable().enabled_engine_ids(conn) == ["google", "duckduckgo"]


def test_an_empty_choice_enables_no_engine_and_no_rewrite(conn):
    db.set_setting(conn, safesearch_table.ENGINES_SETTING, "")
    table = SafeSearchTable()

    assert (table.enabled_engine_ids(conn), table.rewrites(conn)) == ([], [])


def test_rewrites_carry_each_enabled_engines_hosts_and_safe_name(conn):
    db.set_setting(conn, safesearch_table.ENGINES_SETTING, "bing")

    assert SafeSearchTable().rewrites(conn) == [
        {"engine": "bing", "hosts": ["edgeservices.bing.com", "www.bing.com"], "cname": "strict.bing.com"}]


def test_engines_hands_out_copies():
    table = SafeSearchTable()
    table.engines()["bing"]["hosts"].append("evil.example")

    assert "evil.example" not in table.engines()["bing"]["hosts"]


@pytest.mark.parametrize("engine, problem", [
    (_engine(hosts=()), "hosts"),
    (_engine(hosts=("WWW.Example.com",)), "hosts"),
    ({**_engine(), "target": {"a": "192.0.2.1"}}, "cname"),
    ({**_engine(), "target": {"cname": "safe.example.com", "a": "192.0.2.1"}}, "cname"),
    ({**_engine(), "sources": []}, "documentation"),
    ({**_engine(), "label": ""}, "label"),
])
def test_a_malformed_engine_is_refused(tmp_path, engine, problem):
    with pytest.raises(ValueError, match=problem):
        SafeSearchTable(_table_dir(tmp_path, {"example": engine}))


def test_a_host_two_engines_list_is_refused(tmp_path):
    engines = {"one": _engine(), "two": _engine(cname="other.example.com")}

    with pytest.raises(ValueError, match="www.example.com is listed by both one and two"):
        SafeSearchTable(_table_dir(tmp_path, engines))


def test_a_hosts_file_entry_must_start_with_a_dot(tmp_path):
    engine = {**_engine(hosts=()), "hosts_file": "hosts.txt"}

    with pytest.raises(ValueError, match="hosts.txt"):
        SafeSearchTable(_table_dir(tmp_path, {"google": engine}, ["# fetched 2026-10-08 from somewhere", "google.com"]))


@pytest.mark.parametrize("document", ["[]", '{"engines": []}', '{"engines": {"example": "www.example.com"}}',
                                      '{"engines": {"example": {"target": "safe.example.com"}}}'])
def test_a_table_of_the_wrong_shape_is_refused_as_malformed(tmp_path, document):
    (tmp_path / "safesearch.json").write_text(document, encoding="utf-8")

    with pytest.raises(ValueError):
        SafeSearchTable(tmp_path)


def test_the_shared_table_is_read_once_and_again_after_a_file_changes(tmp_path):
    _table_dir(tmp_path, {"example": _engine()})
    first = safesearch_table.shared(tmp_path)

    assert safesearch_table.shared(tmp_path) is first

    _table_dir(tmp_path, {"example": _engine(hosts=("www.example.com", "search.example.com"))})
    second = safesearch_table.shared(tmp_path)

    assert second is not first
    assert second.engines()["example"]["hosts"] == ["search.example.com", "www.example.com"]


def test_the_shared_table_notices_a_changed_hosts_file(tmp_path):
    engine = {**_engine(hosts=()), "hosts_file": "hosts.txt"}
    _table_dir(tmp_path, {"google": engine}, ["# fetched", ".google.com"])
    first = safesearch_table.shared(tmp_path)

    _table_dir(tmp_path, {"google": engine}, ["# fetched", ".google.com", ".google.co.uk"])

    assert safesearch_table.shared(tmp_path).engines()["google"]["hosts"] == ["www.google.co.uk", "www.google.com"]
    assert first.engines()["google"]["hosts"] == ["www.google.com"]


def test_a_failed_read_is_not_kept(tmp_path):
    (tmp_path / "safesearch.json").write_text("{ broken", encoding="utf-8")
    with pytest.raises(ValueError):
        safesearch_table.shared(tmp_path)

    _table_dir(tmp_path, {"example": _engine()})

    assert list(safesearch_table.shared(tmp_path).engines()) == ["example"]
