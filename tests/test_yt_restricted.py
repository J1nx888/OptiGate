"""common/yt_restricted.py: YouTube's Restricted Mode addresses, looked up
in the background and never in the way of a decision (internal #336)."""
from __future__ import annotations

import yt_restricted
from yt_restricted import RestrictedModeAddresses

STRICT, MODERATE = "216.239.38.120", "216.239.38.119"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _addresses(answers, clock=None, started=None):
    calls = []

    def resolve(name):
        calls.append(name)
        answer = answers.get(name)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def start(work):
        if started is not None:
            started.append(work)
        else:
            work()

    return RestrictedModeAddresses(resolve=resolve, clock=clock or _Clock(), start=start), calls


def test_each_address_is_named_by_the_restricted_mode_name_it_came_from():
    addresses, _ = _addresses({"restrict.youtube.com": {STRICT}, "restrictmoderate.youtube.com": {MODERATE}})
    assert addresses.name_for(STRICT) == "restrict.youtube.com"
    assert addresses.name_for(MODERATE) == "restrictmoderate.youtube.com"
    assert addresses.name_for("142.250.72.14") is None


def test_the_lookup_runs_in_the_background_and_says_nothing_until_it_has_answered():
    started = []
    addresses, calls = _addresses({"restrict.youtube.com": {STRICT}, "restrictmoderate.youtube.com": {MODERATE}},
                                  started=started)
    assert addresses.name_for(MODERATE) is None and calls == []
    assert addresses.name_for(MODERATE) is None and len(started) == 1, "one lookup at a time"
    started[0]()
    assert addresses.name_for(MODERATE) == "restrictmoderate.youtube.com"


def test_the_answers_are_kept_for_hours_and_then_looked_up_again():
    clock = _Clock()
    answers = {"restrict.youtube.com": {STRICT}, "restrictmoderate.youtube.com": {MODERATE}}
    addresses, calls = _addresses(answers, clock)
    addresses.name_for(STRICT)
    clock.now += yt_restricted.REFRESH_SECONDS - 1
    addresses.name_for(STRICT)
    assert len(calls) == 2
    answers["restrictmoderate.youtube.com"] = {"216.239.38.121"}
    clock.now += 2
    assert addresses.name_for("216.239.38.121") == "restrictmoderate.youtube.com"
    assert addresses.name_for(MODERATE) is None, "an address YouTube stopped using is forgotten"


def test_a_name_that_fails_keeps_its_old_addresses_and_is_tried_again_sooner():
    clock = _Clock()
    answers = {"restrict.youtube.com": {STRICT}, "restrictmoderate.youtube.com": {MODERATE}}
    addresses, calls = _addresses(answers, clock)
    addresses.name_for(STRICT)
    clock.now += yt_restricted.REFRESH_SECONDS
    answers["restrictmoderate.youtube.com"] = OSError("no answer")
    assert addresses.name_for(MODERATE) == "restrictmoderate.youtube.com"
    calls.clear()
    clock.now += yt_restricted.RETRY_SECONDS
    addresses.name_for(STRICT)
    assert calls == list(yt_restricted.NAMES)


def test_a_lookup_that_breaks_says_why(caplog):
    addresses, _ = _addresses({"restrict.youtube.com": OSError("no route"), "restrictmoderate.youtube.com": {MODERATE}})

    addresses.name_for(MODERATE)

    assert "restrict.youtube.com" in caplog.text and "no route" in caplog.text


def test_nothing_resolving_means_nothing_is_restricted_mode():
    addresses, _ = _addresses({})
    assert addresses.name_for(STRICT) is None


def test_a_missing_or_malformed_address_is_never_restricted_mode():
    addresses, calls = _addresses({"restrict.youtube.com": {STRICT}})
    assert addresses.name_for("-") is None and addresses.name_for("") is None
    assert calls == [], "no lookup for an address that can't match"


def test_a_lookup_that_cannot_start_is_tried_again_later(caplog):
    clock = _Clock()

    def no_threads(work):
        raise RuntimeError("can't start new thread")

    addresses = RestrictedModeAddresses(resolve=lambda name: {STRICT}, clock=clock, start=no_threads)
    assert addresses.name_for(STRICT) is None
    assert "can't start new thread" in caplog.text
