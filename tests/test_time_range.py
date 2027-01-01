"""The period a page shows, resolved once into a window and cut into bars
(internal #254): dashboard/services/time_range.py."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timedelta, timezone

import pytest

from services.time_range import (
    CUSTOM, DAY, DEFAULT_PRESET, FIVE_MINUTES, HOUR, MAX_CUSTOM_DAYS, ROLLING_PRESETS, TODAY, TimeRange,
)

NEW_YORK = zoneinfo.ZoneInfo("America/New_York")
UTC = timezone.utc
# Saturday 3:20:30 PM in New York, 19:20:30 UTC.
NOW = datetime(2026, 10, 10, 15, 20, 30, tzinfo=NEW_YORK)


def _range(tz=NEW_YORK, now=NOW, **args) -> TimeRange:
    return TimeRange.from_args(args, tz, now)


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _edges(bars) -> list[tuple[str, str, bool]]:
    return [(b["start"], b["end"], b["partial"]) for b in (bar.to_json() for bar in bars.items)]


# ---- the window ----

@pytest.mark.parametrize("key", list(ROLLING_PRESETS))
def test_every_other_preset_is_rolling_and_ends_now(key):
    period = _range(range=key)
    assert period.preset == key
    assert period.end == NOW.astimezone(UTC)
    assert period.end - period.start == ROLLING_PRESETS[key]
    assert period.error is None


def test_today_starts_at_local_midnight_and_ends_now():
    period = _range(range=TODAY)
    assert period.start == datetime(2026, 10, 10, 0, 0, tzinfo=NEW_YORK)
    assert period.end == NOW.astimezone(UTC)
    assert period.sql() == ("ts >= ?", ["2026-10-10T04:00:00Z"])


@pytest.mark.parametrize("day, midnight, hours", [
    (datetime(2026, 3, 8, 12, 0, tzinfo=NEW_YORK), "2026-03-08T05:00:00Z", 11),   # spring forward at 2 AM
    (datetime(2026, 11, 1, 12, 0, tzinfo=NEW_YORK), "2026-11-01T04:00:00Z", 13),  # fall back at 2 AM
])
def test_today_starts_at_its_own_midnight_on_the_days_the_clock_changes(day, midnight, hours):
    period = _range(now=day, range=TODAY)
    assert period.start == _utc(midnight)
    assert period.end - period.start == timedelta(hours=hours)
    assert len(period.bars()) == hours


def test_today_starts_after_a_midnight_the_clock_skips():
    # Havana springs forward at midnight: the day starts at 1 AM.
    havana = zoneinfo.ZoneInfo("America/Havana")
    period = _range(tz=havana, now=datetime(2026, 3, 8, 12, 0, tzinfo=havana), range=TODAY)
    assert period.start == datetime(2026, 3, 8, 5, 0, tzinfo=UTC)


def test_the_first_moment_of_today_is_one_short_bar():
    midnight = datetime(2026, 10, 10, 0, 0, tzinfo=NEW_YORK)
    assert len(_range(now=midnight, range=TODAY).bars()) == 1
    assert _range(now=midnight + timedelta(minutes=3), range=TODAY).unit == FIVE_MINUTES


def test_last_24_hours_is_not_today():
    """The bug in internal #254: "Last 1 day" meant today since midnight."""
    period = _range(range="24h")
    assert period.start == datetime(2026, 10, 9, 15, 20, 30, tzinfo=NEW_YORK)


def test_nothing_chosen_is_the_default_preset():
    assert _range().preset == DEFAULT_PRESET == TODAY
    assert _range().is_default
    assert _range(days="").preset == DEFAULT_PRESET


@pytest.mark.parametrize("days, preset", [("1", "24h"), ("3", "3d"), ("7", "7d"), ("14", "14d"), ("30", "30d"),
                                          ("5", "7d"), ("x", "7d")])
def test_old_days_addresses_open_the_same_length_of_time(days, preset):
    assert _range(days=days).preset == preset


def test_a_range_wins_over_the_old_days():
    assert _range(range="1h", days="30").preset == "1h"


def test_a_custom_range_is_read_in_the_household_time_zone():
    period = _range(range=CUSTOM, **{"from": "2026-10-09T09:00", "to": "2026-10-09T15:00"})
    assert period.is_custom
    assert period.start == datetime(2026, 10, 9, 13, 0, tzinfo=UTC)
    assert period.end == datetime(2026, 10, 9, 19, 0, tzinfo=UTC)
    assert period.to_json()["from"] == "2026-10-09T09:00"
    assert period.to_json()["to"] == "2026-10-09T15:00"


def test_a_custom_range_across_a_daylight_saving_change_keeps_each_end_s_own_offset():
    # New York falls back on 2026-11-01 at 2 AM: EDT before, EST after.
    now = datetime(2026, 11, 5, 12, 0, tzinfo=NEW_YORK)
    period = _range(now=now, range=CUSTOM, **{"from": "2026-10-31T09:00", "to": "2026-11-01T15:00"})
    assert period.start == datetime(2026, 10, 31, 13, 0, tzinfo=UTC)
    assert period.end == datetime(2026, 11, 1, 20, 0, tzinfo=UTC)
    assert period.end - period.start == timedelta(hours=31)


def test_from_and_to_alone_mean_a_custom_range():
    assert _range(**{"from": "2026-10-09T09:00", "to": "2026-10-09T15:00"}).is_custom


def test_a_custom_end_in_the_future_is_cut_to_now():
    period = _range(range=CUSTOM, **{"from": "2026-10-10T09:00", "to": "2026-10-11T09:00"})
    assert period.end == NOW.astimezone(UTC)
    assert period.error is None


@pytest.mark.parametrize("start, end, code", [
    ("2026-10-09T15:00", "2026-10-09T09:00", "time_range.order"),
    ("2026-10-09T09:00", "2026-10-09T09:00", "time_range.order"),
    ("2026-10-11T09:00", "2026-10-12T09:00", "time_range.future"),
    ("2026-06-01T00:00", "2026-10-01T00:00", "time_range.too_long"),
    ("yesterday", "2026-10-09T09:00", "time_range.invalid"),
    ("", "2026-10-09T09:00", "time_range.invalid"),
])
def test_a_refused_custom_range_says_why_and_shows_the_default(start, end, code):
    period = _range(range=CUSTOM, **{"from": start, "to": end})
    assert period.error is not None and period.error.code == code
    assert period.preset == DEFAULT_PRESET
    assert period.to_json()["error"]["code"] == code


def test_the_longest_custom_range_is_allowed():
    start = NOW - timedelta(days=MAX_CUSTOM_DAYS)
    period = _range(range=CUSTOM, **{"from": start.strftime("%Y-%m-%dT%H:%M"),
                                     "to": NOW.strftime("%Y-%m-%dT%H:%M")})
    assert period.error is None


def test_a_preset_has_no_upper_bound_and_a_custom_range_does():
    assert _range(range="24h").sql() == ("ts >= ?", ["2026-10-09T19:20:30Z"])
    custom = _range(range=CUSTOM, **{"from": "2026-10-09T09:00", "to": "2026-10-09T15:00"})
    assert custom.sql() == ("ts >= ? AND ts < ?", ["2026-10-09T13:00:00Z", "2026-10-09T19:00:00Z"])


# ---- bar sizes ----

@pytest.mark.parametrize("key, unit", [("1h", FIVE_MINUTES), ("24h", HOUR), ("3d", HOUR), ("7d", DAY),
                                       ("14d", DAY), ("30d", DAY)])
def test_the_bar_size_follows_the_length_of_the_window(key, unit):
    assert _range(range=key).unit == unit


def test_last_hour_is_cut_every_5_minutes_with_partial_ends():
    bars = _range(range="1h").bars()
    edges = _edges(bars)
    assert edges[0] == ("2026-10-10T18:20:30Z", "2026-10-10T18:25:00Z", True)
    assert edges[1] == ("2026-10-10T18:25:00Z", "2026-10-10T18:30:00Z", False)
    assert edges[-1] == ("2026-10-10T19:20:00Z", "2026-10-10T19:20:30Z", True)
    assert len(bars) == 13


def test_last_24_hours_is_cut_on_the_hour():
    bars = _range(range="24h").bars()
    assert len(bars) == 25
    assert _edges(bars)[0] == ("2026-10-09T19:20:30Z", "2026-10-09T20:00:00Z", True)
    assert _edges(bars)[-1] == ("2026-10-10T19:00:00Z", "2026-10-10T19:20:30Z", True)


def test_days_are_cut_at_local_midnight():
    bars = _range(range="7d").bars()
    edges = _edges(bars)
    assert len(bars) == 8
    # Local midnight in New York is 04:00 UTC in October.
    assert edges[0] == ("2026-10-03T19:20:30Z", "2026-10-04T04:00:00Z", True)
    assert edges[1] == ("2026-10-04T04:00:00Z", "2026-10-05T04:00:00Z", False)
    assert edges[-1] == ("2026-10-10T04:00:00Z", "2026-10-10T19:20:30Z", True)


def test_a_window_on_whole_boundaries_has_no_partial_bar():
    period = _range(range=CUSTOM, **{"from": "2026-10-01T00:00", "to": "2026-10-08T00:00"})
    assert [bar.partial for bar in period.bars().items] == [False] * 7


def test_a_day_is_as_long_as_the_clock_says_at_a_daylight_saving_change():
    now = datetime(2026, 11, 5, 12, 0, tzinfo=NEW_YORK)
    period = _range(now=now, range=CUSTOM, **{"from": "2026-10-30T00:00", "to": "2026-11-03T00:00"})
    lengths = [bar.end - bar.start for bar in period.bars().items]
    assert lengths == [timedelta(hours=24), timedelta(hours=24), timedelta(hours=25), timedelta(hours=24)]
    assert _edges(period.bars())[2] == ("2026-11-01T04:00:00Z", "2026-11-02T05:00:00Z", False)


def test_spring_forward_gives_a_23_hour_day():
    now = datetime(2026, 3, 20, 12, 0, tzinfo=NEW_YORK)
    period = _range(now=now, range=CUSTOM, **{"from": "2026-03-07T00:00", "to": "2026-03-11T00:00"})
    lengths = [bar.end - bar.start for bar in period.bars().items]
    assert lengths == [timedelta(hours=24), timedelta(hours=23), timedelta(hours=24), timedelta(hours=24)]


def test_hour_bars_show_the_repeated_hour_twice_when_clocks_fall_back():
    now = datetime(2026, 11, 5, 12, 0, tzinfo=NEW_YORK)
    period = _range(now=now, range=CUSTOM, **{"from": "2026-11-01T00:00", "to": "2026-11-01T04:00"})
    bars = period.bars()
    local_hours = [bar.start.astimezone(NEW_YORK).hour for bar in bars.items]
    assert local_hours == [0, 1, 1, 2, 3]
    assert all(bar.end - bar.start == timedelta(hours=1) for bar in bars.items)


def test_a_custom_range_with_a_midnight_that_does_not_exist_still_moves_day_by_day():
    # Havana springs forward at midnight: 2026-03-08 00:00 never happens.
    havana = zoneinfo.ZoneInfo("America/Havana")
    now = datetime(2026, 3, 20, 12, 0, tzinfo=havana)
    period = _range(tz=havana, now=now, range=CUSTOM, **{"from": "2026-03-06T00:00", "to": "2026-03-10T00:00"})
    starts = [bar.start.astimezone(havana).date().isoformat() for bar in period.bars().items]
    assert starts == ["2026-03-06", "2026-03-07", "2026-03-08", "2026-03-09"]


# ---- folding grouped rows into bars ----

def test_a_stored_timestamp_or_its_hour_lands_in_its_bar():
    bars = _range(range="7d").bars()
    assert bars.index_of("2026-10-04T03:59:59Z") == 0
    assert bars.index_of("2026-10-04T04:00:00Z") == 1
    assert bars.index_of("2026-10-04T04") == 1
    # Before the first bar: a row late in the first bar's first hour.
    assert bars.index_of("2026-10-03T19") == 0
    # Logged while the page was being built.
    assert bars.index_of("2026-10-10T19:20:31Z") == len(bars) - 1


@pytest.mark.parametrize("zone, key, length", [
    ("America/New_York", "7d", len("2026-10-10T19")),
    ("America/New_York", "24h", len("2026-10-10T19")),
    ("America/New_York", "1h", len("2026-10-10T19:20")),
    ("Asia/Kolkata", "7d", len("2026-10-10T19:2")),
    ("Asia/Kathmandu", "24h", len("2026-10-10T19:20")),
])
def test_rows_are_grouped_by_the_longest_part_that_never_straddles_a_bar(zone, key, length):
    tz = zoneinfo.ZoneInfo(zone)
    assert _range(tz=tz, now=NOW.astimezone(tz), range=key).bars().prefix_length() == length


# ---- hours only ----

def test_a_window_widened_to_whole_hours_starts_on_the_hour_and_a_preset_still_ends_now():
    hours = _range(range="1h").widened_to_hours()
    assert hours.start == datetime(2026, 10, 10, 18, 0, tzinfo=UTC)
    assert hours.end == NOW.astimezone(UTC)


def test_a_custom_window_widened_to_whole_hours_ends_after_its_last_hour():
    period = _range(range=CUSTOM, **{"from": "2026-10-09T09:15", "to": "2026-10-09T10:45"})
    hours = period.widened_to_hours()
    assert (hours.start, hours.end) == (datetime(2026, 10, 9, 13, 0, tzinfo=UTC),
                                        datetime(2026, 10, 9, 15, 0, tzinfo=UTC))


@pytest.mark.parametrize("start, zone", [("0001-01-01T00:00", "Asia/Tokyo"), ("9999-12-31T23:59", "America/New_York")],
                         ids=["before-the-first-year", "after-the-last-year"])
def test_a_time_no_calendar_reaches_in_utc_is_not_a_time(start, zone):
    period = _range(tz=zoneinfo.ZoneInfo(zone), **{"range": CUSTOM, "from": start, "to": start})
    assert period.error.code == "time_range.invalid"
