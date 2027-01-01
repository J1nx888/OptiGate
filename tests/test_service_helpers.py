"""Small pure rules in dashboard/services/, tested directly. Moved from the
classic interface's test file (the internal planning notes), which reached them through
dashboard.py aliases; the API tests cover the same rules end to end
(the internal planning notes)."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timezone

import pytest

from services import devices, overrides, patterns, schedules
from services.result import ServiceError


# ---- patterns: a pasted path or URL, not hand-written regex

def test_extract_path_from_a_bare_path():
    assert patterns.extract_path("/comics/foo") == "/comics/foo"


def test_extract_path_from_a_full_url():
    assert patterns.extract_path("https://example.com/comics/foo") == "/comics/foo"


def test_extract_path_from_a_schemeless_host_and_path():
    assert patterns.extract_path("example.com/comics/foo") == "/comics/foo"


def test_extract_path_strips_query_string_via_path_to_pattern():
    assert patterns.extract_path("/comics/foo?ref=1") == "/comics/foo"


def test_path_to_pattern_strips_query_anchors_and_escapes():
    assert patterns.path_to_pattern("/comics/some-comic?ref=1") == r"^/comics/some\-comic"
    assert patterns.path_to_pattern("/a.b/c") == r"^/a\.b/c"


def test_path_to_pattern_bare_root_is_end_anchored_not_a_prefix():
    """Approving "/" almost always means "just the homepage" -- without an
    end anchor this would produce `^/`, which matches the START of every
    path on the domain (every path begins with "/"), silently opening the
    entire site. Found live 2026-09-19 on asurascans.com."""
    assert patterns.path_to_pattern("/") == r"^/$"
    assert patterns.path_to_pattern(None) == r"^/$"
    assert patterns.path_to_pattern("") == r"^/$"


def test_extract_domain_handles_bare_domain_path_and_full_url():
    """Categories' "Add many domains at once" paste."""
    assert patterns.extract_domain("example.com") == "example.com"
    assert patterns.extract_domain("www.example.com") == "example.com"
    assert patterns.extract_domain("https://www.example.com/some/page") == "example.com"
    assert patterns.extract_domain("example.com/some/page") == "example.com"
    assert patterns.extract_domain("  ") is None
    assert patterns.extract_domain("# a comment") is None


@pytest.mark.parametrize("raw, ok", [
    (r"cdn[0-9]+\.example\.com", True),
    (r"(a|b)\.example\.com", True),
    (r"(?P<name>a|b)\.example\.com", False),  # the DNS App skipped it, so the site opened (internal #823)
    (r"(?i)site\.com", False),          # compiles alone, fails once wrapped (Python 3.11+)
    (r"foo(?=bar)\.com", False),         # lookahead: no linear-time engine matches it
    (r"(?<!x)foo\.com", False),          # lookbehind
    (r"(a)\1\.com", False),              # backreference
])
def test_raw_regex_domain_patterns_are_validated_as_used(raw, ok):
    """internal #111: validation compiled the raw pattern, not the wrapped form
    every consumer compiles, and accepted features a linear-time engine lacks."""
    try:
        patterns.parse_domain_pattern(raw, True)
        accepted = True
    except ServiceError:
        accepted = False
    assert accepted is ok, raw


# ---- devices

def test_normalize_mac_accepts_colon_and_hyphen_forms():
    assert devices.normalize_mac("AA:BB:CC:DD:EE:FF") == "aa:bb:cc:dd:ee:ff"
    assert devices.normalize_mac("aa-bb-cc-dd-ee-ff") == "aa:bb:cc:dd:ee:ff"
    assert devices.normalize_mac("not a mac") is None
    assert devices.normalize_mac("aa:bb:cc:dd:ee") is None
    assert devices.normalize_mac("") is None


def test_parse_device_assignment_variants():
    assert devices.parse_device_assignment("") == (None, None, 0)
    assert devices.parse_device_assignment("ignored") == (None, None, 1)
    assert devices.parse_device_assignment("user:7") == (7, None, 0)
    assert devices.parse_device_assignment("group:3") == (None, 3, 0)
    # Malformed input falls back to unassigned rather than raising.
    assert devices.parse_device_assignment("user:not-a-number") == (None, None, 0)
    assert devices.parse_device_assignment("garbage") == (None, None, 0)


# ---- schedules and "Shift mode now" until a time of day (internal #28)

def test_format_days():
    assert schedules.format_days("mon,tue,wed,thu,fri") == "Mon–Fri"
    assert schedules.format_days("sat,sun") == "Sat, Sun"
    assert schedules.format_days("mon,wed,thu,fri,sun") == "Mon, Wed–Fri, Sun"
    assert schedules.format_days("mon,tue,wed,thu,fri,sat,sun") == "Every day"


def test_next_wall_clock_is_today_when_still_ahead_else_tomorrow():
    ny = zoneinfo.ZoneInfo("America/New_York")
    now = datetime(2026, 9, 24, 17, 0, tzinfo=timezone.utc)  # 13:00 EDT

    later = overrides.next_wall_clock("16:00", ny, now)
    assert (later.date().isoformat(), later.hour, later.minute) == ("2026-09-24", 16, 0)
    assert overrides.wall_clock_label(later, now) == "4:00 PM EDT today"

    passed = overrides.next_wall_clock("07:30", ny, now)
    assert (passed.date().isoformat(), passed.hour, passed.minute) == ("2026-09-25", 7, 30)
    assert overrides.wall_clock_label(passed, now) == "7:30 AM EDT tomorrow"

    # Exactly now counts as passed: never a zero-length override.
    assert overrides.next_wall_clock("13:00", ny, now).date().isoformat() == "2026-09-25"


def test_next_wall_clock_crosses_a_dst_change_on_the_wall_clock():
    ny = zoneinfo.ZoneInfo("America/New_York")
    # 2026-11-01 is the fall-back day: 23:00 EDT on Oct 31 -> 07:00 EST.
    now = datetime(2026, 11, 1, 3, 0, tzinfo=timezone.utc)
    ends = overrides.next_wall_clock("07:00", ny, now)
    assert ends.astimezone(timezone.utc) == datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
    assert overrides.wall_clock_label(ends, now) == "7:00 AM EST tomorrow"


def test_next_wall_clock_rejects_malformed_input():
    now = datetime(2026, 9, 24, 17, 0, tzinfo=timezone.utc)
    for bad in ("25:00", "4pm", "", "16:60"):
        assert overrides.next_wall_clock(bad, zoneinfo.ZoneInfo("UTC"), now) is None
