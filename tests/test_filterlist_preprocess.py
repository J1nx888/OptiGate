"""common/filterlist_preprocess.py: a list's !#include files read in place, and its !#if blocks applied
in a fixed environment (uBlock Origin on desktop Chromium)."""
from __future__ import annotations

import codecs

import pytest

from filterlist_preprocess import Condition, IncludeError, ListPreprocessor

LIST = "https://lists.example/filters/main.txt"


class FakeFetch:
    """The text for each address; an exception stored for an address is raised. Records each fetch."""

    def __init__(self, texts: dict) -> None:
        self.texts = texts
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        text = self.texts[url]
        if isinstance(text, Exception):
            raise text
        return text


def _expand(text: str, texts: dict | None = None, url: str | None = LIST, **limits):
    fetch = FakeFetch(texts or {})
    return ListPreprocessor(fetch, **limits).expand(text, url), fetch


def test_an_include_is_read_in_place_of_its_line():
    expanded, fetch = _expand(
        "||a.example^\n!#include more.txt\n||c.example^",
        {"https://lists.example/filters/more.txt": "||b.example^\n||b2.example^"},
    )

    assert expanded.text == "||a.example^\n||b.example^\n||b2.example^\n||c.example^"
    assert expanded.includes == ("https://lists.example/filters/more.txt",)
    assert (fetch.urls, expanded.excluded) == (["https://lists.example/filters/more.txt"], frozenset())


def test_a_nested_include_is_resolved_against_the_file_that_includes_it():
    expanded, fetch = _expand("!#include sub/a.txt", {
        "https://lists.example/filters/sub/a.txt": "!#include b.txt",
        "https://lists.example/filters/sub/b.txt": "||b.example^",
    })

    assert expanded.text == "||b.example^"
    assert fetch.urls == ["https://lists.example/filters/sub/a.txt", "https://lists.example/filters/sub/b.txt"]


@pytest.mark.parametrize("path", [
    "https://other.example/filters/x.txt",  # another site
    "//other.example/x.txt",                # another site, scheme-relative
    "/filters/x.txt",                       # the same site, from its root
    "../x.txt",                             # out of the list's directory
    "sub/../../x.txt",
    "%2e%2e/x.txt",
    "c:x.txt",
    "http://[x/y.txt",                      # not an address at all
])
def test_an_include_outside_the_lists_own_directory_fails_the_list(path):
    with pytest.raises(IncludeError):
        _expand(f"!#include {path}", {})


def test_includes_nest_three_deep_and_no_deeper():
    texts = {f"https://lists.example/filters/{n}.txt": f"!#include {n + 1}.txt" for n in range(1, 4)}
    texts["https://lists.example/filters/4.txt"] = "||deep.example^"

    with pytest.raises(IncludeError, match="3 deep"):
        _expand("!#include 1.txt", texts)

    texts["https://lists.example/filters/3.txt"] = "||three.example^"
    assert _expand("!#include 1.txt", texts)[0].text == "||three.example^"


@pytest.mark.parametrize("texts", [
    {"https://lists.example/filters/a.txt": "!#include main.txt"},
    {"https://lists.example/filters/a.txt": "!#include b.txt", "https://lists.example/filters/b.txt": "!#include a.txt"},
])
def test_a_cycle_fails_the_list(texts):
    with pytest.raises(IncludeError, match="includes it"):
        _expand("!#include a.txt", texts)


def test_a_file_included_twice_is_read_once():
    expanded, fetch = _expand("!#include a.txt\n!#include b.txt", {
        "https://lists.example/filters/a.txt": "!#include shared.txt",
        "https://lists.example/filters/b.txt": "!#include shared.txt",
        "https://lists.example/filters/shared.txt": "||shared.example^",
    })

    assert expanded.text == "||shared.example^"
    assert fetch.urls.count("https://lists.example/filters/shared.txt") == 1


def test_the_list_and_its_includes_together_may_not_pass_the_size_cap():
    with pytest.raises(IncludeError, match="more than 40 bytes"):
        _expand("x" * 30 + "\n!#include a.txt", {"https://lists.example/filters/a.txt": "y" * 20}, max_bytes=40)


def test_a_failed_include_fails_the_list_with_the_fetch_error():
    with pytest.raises(RuntimeError, match="HTTP 503"):
        _expand("!#include a.txt", {"https://lists.example/filters/a.txt": RuntimeError("HTTP 503 fetching a.txt")})


def test_a_local_list_keeps_its_include_lines_and_fetches_nothing():
    expanded, fetch = _expand("||a.example^\n!#include more.txt", {}, url=None)

    assert (expanded.text, expanded.includes, fetch.urls) == ("||a.example^\n!#include more.txt", (), [])


def test_an_if_block_applies_only_when_its_condition_holds_and_its_lines_keep_their_numbers():
    text = "\n".join([
        "||a.example^",            # 1
        "!#if env_mobile",         # 2
        "||mobile.example^",       # 3
        "!#else",                  # 4
        "||desktop.example^",      # 5
        "!#endif",                 # 6
        "!#if env_chromium",       # 7
        "||chromium.example^",     # 8
        "!#endif",                 # 9
    ])

    expanded, _fetch = _expand(text)

    assert expanded.text == text
    assert expanded.excluded == {3}


@pytest.mark.parametrize("condition, holds", [
    ("ext_ublock", True),
    ("env_chromium", True),
    ("env_firefox", False),
    ("env_mobile", False),
    ("cap_html_filtering", False),
    ("ext_ubol", False),
    ("false", False),
    ("some_future_name", False),
    ("!env_mobile", True),
    ("ext_ublock && !env_mobile", True),
    ("env_firefox || env_chromium", True),
    ("env_firefox || env_safari && ext_ublock", False),
    ("(env_firefox || env_chromium) && !ext_ubol", True),
    ("!(ext_ublock && env_chromium)", False),
])
def test_conditions_hold_in_ublock_origin_on_desktop_chromium(condition, holds):
    assert Condition().holds(condition) is holds


@pytest.mark.parametrize("condition", ["", "(env_chromium", "env_chromium &&", "env_chromium & ext_ublock", "&& x", "a b"])
def test_a_condition_that_does_not_parse_is_none(condition):
    assert Condition().holds(condition) is None


def test_a_malformed_condition_leaves_out_both_branches_of_its_block():
    text = "!#if env_chromium &&\n||a.example^\n!#else\n||b.example^\n!#endif\n||c.example^"

    assert _expand(text)[0].excluded == {2, 4}


def test_nested_blocks_apply_only_inside_an_applying_block():
    text = "\n".join([
        "!#if env_mobile",         # 1
        "!#if ext_ublock",         # 2
        "||inner.example^",        # 3: its outer block is out
        "!#endif",                 # 4
        "!#else",                  # 5
        "!#if !ext_ublock",        # 6
        "||not-ublock.example^",   # 7
        "!#else",                  # 8
        "||ublock.example^",       # 9
        "!#endif",                 # 10
        "!#endif",                 # 11
    ])

    assert _expand(text)[0].excluded == {3, 7}


def test_a_second_else_and_an_unclosed_block_leave_out_the_rest():
    text = "!#if env_chromium\n||a.example^\n!#else\n||b.example^\n!#else\n||c.example^\n!#endif\n!#if false\n||d.example^"

    assert _expand(text)[0].excluded == {4, 6, 9}


def test_a_stray_else_or_endif_is_a_comment():
    expanded, _fetch = _expand("!#endif\n||a.example^\n!#else\n||b.example^")

    assert (expanded.text, expanded.excluded) == ("!#endif\n||a.example^\n!#else\n||b.example^", frozenset())


def test_an_include_a_condition_leaves_out_is_neither_fetched_nor_a_failure():
    expanded, fetch = _expand("!#if env_mobile\n!#include mobile.txt\n!#endif", {})

    assert (fetch.urls, expanded.excluded, expanded.includes) == ([], {2}, ())


def test_an_included_files_own_conditions_apply_and_its_lines_are_numbered_in_place():
    expanded, _fetch = _expand("||a.example^\n!#include more.txt\n||z.example^", {
        "https://lists.example/filters/more.txt": "!#if env_firefox\n||firefox.example^\n!#endif",
    })

    assert expanded.text == "||a.example^\n!#if env_firefox\n||firefox.example^\n!#endif\n||z.example^"
    assert expanded.excluded == {3}


def test_a_byte_order_mark_is_not_part_of_the_first_line():
    bom = codecs.BOM_UTF8.decode("utf-8")

    assert _expand(bom + "! Title: Ads\n||a.example^")[0].text == "! Title: Ads\n||a.example^"


def test_no_include_is_started_once_the_includes_took_too_long():
    now = [0.0]

    def slow(url: str) -> str:
        now[0] += 400.0
        return "||b.example^"

    preprocessor = ListPreprocessor(slow, clock=lambda: now[0])
    assert preprocessor.expand("!#include a.txt\n!#include b.txt", LIST).text == "||b.example^\n||b.example^"
    with pytest.raises(IncludeError, match="took more than 600 seconds"):
        preprocessor.expand("!#include a.txt\n!#include b.txt\n!#include c.txt", LIST)


def test_a_condition_nested_too_deep_to_read_leaves_out_its_block():
    condition = "(" * 5000 + "ext_ublock" + ")" * 5000
    expanded, _fetch = _expand(f"!#if {condition}\n||a.example^\n!#endif\n||b.example^")
    assert expanded.excluded == {2}
