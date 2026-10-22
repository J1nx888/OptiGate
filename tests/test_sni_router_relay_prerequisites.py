"""controller/sni_router_sync.py's _check_relay_prerequisites(): the
host-level state sni-router's Squid relay depends on but can't enforce
from inside its own container (the internal development log, 2026-09-21+, Bugs 2/3a/3b).
Both inputs are injected -- no dependency on the test machine's own
kernel state or `ip` binary."""
from __future__ import annotations

import pytest

import db
import sni_router_sync

RULE_PRESENT = (
    "0:\tfrom all lookup local\n"
    "32765:\tfrom all fwmark 0xc15 lookup 3140\n"
    "32766:\tfrom all lookup main\n"
    "32767:\tfrom all lookup default\n"
)
RULE_MISSING = (
    "0:\tfrom all lookup local\n"
    "32766:\tfrom all lookup main\n"
    "32767:\tfrom all lookup default\n"
)


def _route_localnet(tmp_path, value: str):
    path = tmp_path / "route_localnet"
    path.write_text(value + "\n")
    return path


def test_passes_when_route_localnet_is_on_and_policy_rule_present(tmp_path):
    sni_router_sync._check_relay_prerequisites(
        route_localnet_path=_route_localnet(tmp_path, "1"),
        read_ip_rules=lambda: RULE_PRESENT,
    )


def test_reports_route_localnet_off(tmp_path):
    with pytest.raises(sni_router_sync.SniRouterRelayError, match="route_localnet is 0"):
        sni_router_sync._check_relay_prerequisites(
            route_localnet_path=_route_localnet(tmp_path, "0"),
            read_ip_rules=lambda: RULE_PRESENT,
        )


def test_reports_missing_policy_rule(tmp_path):
    with pytest.raises(sni_router_sync.SniRouterRelayError, match="fwmark 0xc15 lookup 3140"):
        sni_router_sync._check_relay_prerequisites(
            route_localnet_path=_route_localnet(tmp_path, "1"),
            read_ip_rules=lambda: RULE_MISSING,
        )


def test_reports_both_problems_together(tmp_path):
    with pytest.raises(sni_router_sync.SniRouterRelayError) as exc_info:
        sni_router_sync._check_relay_prerequisites(
            route_localnet_path=_route_localnet(tmp_path, "0"),
            read_ip_rules=lambda: RULE_MISSING,
        )
    assert "route_localnet" in str(exc_info.value)
    assert "policy rule" in str(exc_info.value)


def test_a_different_mark_or_table_does_not_count(tmp_path):
    lookalike = RULE_MISSING + "32764:\tfrom all fwmark 0x2 lookup 100\n"
    with pytest.raises(sni_router_sync.SniRouterRelayError):
        sni_router_sync._check_relay_prerequisites(
            route_localnet_path=_route_localnet(tmp_path, "1"),
            read_ip_rules=lambda: lookalike,
        )


def test_unreadable_inputs_are_skipped_not_reported(tmp_path):
    """No host network visibility (tests, dev machines) means "can't
    tell", not "broken" -- must not report a relay problem."""
    sni_router_sync._check_relay_prerequisites(
        route_localnet_path=tmp_path / "does-not-exist",
        read_ip_rules=lambda: None,
    )


# ---- how sync_once() records the result (runs without AF_UNIX) ----

def _relay_events(conn):
    return [
        (r["severity"], r["message"])
        for r in conn.execute("SELECT severity, message FROM system_events WHERE source = 'sni_router_relay' ORDER BY id")
    ]


def test_relay_problem_events_are_logged_on_transitions_only(conn):
    sni_router_sync._record_relay_problem(conn, "route_localnet is 0")
    sni_router_sync._record_relay_problem(conn, "route_localnet is 0")
    sni_router_sync._record_relay_problem(conn, None)
    sni_router_sync._record_relay_problem(conn, None)

    assert _relay_events(conn) == [("error", "route_localnet is 0"), ("recovery", "sni-router's Squid relay prerequisites are back")]
    assert db.get_setting(conn, sni_router_sync.RELAY_PROBLEM_SETTING) is None
