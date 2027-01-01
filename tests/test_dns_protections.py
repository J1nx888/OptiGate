"""common/dns_protections.py: validation, storage and the policy block of the
DNS protections (AAAA filtering, rebinding protection and its exceptions)."""
from __future__ import annotations

import json

import pytest

import db
from dns_protections import ProtectionSettings, ProtectionSettingsError


def test_both_protections_are_on_with_no_exceptions_by_default(conn):
    assert ProtectionSettings.load(conn).to_json() == {"aaaa_filter": True, "rebinding": True, "rebinding_allowed": []}


def test_exceptions_are_lower_cased_deduplicated_and_sorted():
    protections = ProtectionSettings(False, True, [" Plex.Direct. ", "home.arpa", "", "plex.direct", "lan"])

    assert protections.to_json() == {
        "aaaa_filter": False, "rebinding": True, "rebinding_allowed": ["home.arpa", "lan", "plex.direct"],
    }


@pytest.mark.parametrize("value", [
    "*.plex.direct",
    "http://plex.direct",
    "plex..direct",
    ".plex.direct",
    "plex direct",
    "bücher.example",
    "a" * 64 + ".example",
    ("a" * 62 + ".") * 4 + "example",
])
def test_a_value_that_is_not_a_plain_name_is_refused(value):
    with pytest.raises(ProtectionSettingsError) as refused:
        ProtectionSettings(True, True, ["plex.direct", value])

    assert (refused.value.code, refused.value.params, refused.value.field) == (
        "settings.protections.bad_suffix", {"value": value}, "rebinding_allowed")


def test_a_refused_line_is_shown_cut_short():
    with pytest.raises(ProtectionSettingsError) as refused:
        ProtectionSettings(True, True, ["x" * 5000])

    assert refused.value.params == {"value": "x" * 300 + "…"}
    assert len(refused.value.text) < 420


def test_fifty_exceptions_are_allowed_and_fifty_one_refused():
    names = [f"n{i}.example" for i in range(51)]
    assert len(ProtectionSettings(True, True, names[:50]).rebinding_allowed) == 50

    with pytest.raises(ProtectionSettingsError) as refused:
        ProtectionSettings(True, True, names)

    assert (refused.value.code, refused.value.params, refused.value.field) == (
        "settings.protections.too_many_names", {"max": "50"}, "rebinding_allowed")


def test_saved_protections_load_back(conn):
    ProtectionSettings(False, False, ["plex.direct"]).save(conn)

    assert (db.get_setting(conn, "dns_aaaa_filter"), db.get_setting(conn, "dns_rebinding_protection"),
            db.get_setting(conn, "dns_rebinding_allowed")) == ("0", "0", '["plex.direct"]')
    assert ProtectionSettings.load(conn).to_json() == {
        "aaaa_filter": False, "rebinding": False, "rebinding_allowed": ["plex.direct"],
    }


@pytest.mark.parametrize("stored", [
    "not json",
    '{"plex.direct": 1}',
    "[1, 2]",
    '["*.bad"]',
    json.dumps([f"n{i}.example" for i in range(51)]),
])
def test_an_unreadable_exception_list_loads_as_none(conn, stored):
    db.set_setting(conn, "dns_rebinding_allowed", stored)

    assert ProtectionSettings.load(conn).rebinding_allowed == ()


@pytest.mark.parametrize("stored, expected", [("0", False), ("1", True), ("", True), ("yes", True)])
def test_only_a_stored_zero_turns_a_switch_off(conn, stored, expected):
    db.set_setting(conn, "dns_aaaa_filter", stored)
    db.set_setting(conn, "dns_rebinding_protection", stored)
    protections = ProtectionSettings.load(conn)

    assert (protections.aaaa_filter, protections.rebinding) == (expected, expected)
