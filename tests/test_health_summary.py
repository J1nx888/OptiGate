"""System → Health's per-part status (services/health.health_summary) and
the sidebar's "!" count (owner request 2026-10-02)."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from services.health import health_summary

NOW = datetime(2026, 10, 2, 18, 0, tzinfo=timezone.utc)


def _iso(**ago):
    return (NOW - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sub(**over):
    return {"mode": "running", "stale": False, "up": True, "badge": "allowed", "last_healthy_at": _iso(seconds=5),
            **over}


HEALTHY = {
    "interception": {
        "controller": {**_sub(), "fail_open_reason": None, "still_intercepting": None},
        "nftables": _sub(),
        "sni_router": _sub(),
    },
    "dns": {"state": "running", "tone": "ok", "skipped_regex_count": 0, "events_dropped": 0, "policy_error": None,
            "alert": None},
    "dns_pinning": {"mode": "report", "stale": False, "total": 0,
                    "counts": {"recorded": 0, "blocked": 0, "expected": 0}},
    "arp_stalls": {"detector_enabled": True, "incidents": []},
    "report_log": {"dropped": 0, "last_dropped_at": None},
    "category_lists": {"subscriptions": 18, "empty": [], "download_requested_at": None},
    "nic": {"available": True, "interface": "enp1s0", "rx_missed_errors_since_baseline": 0,
            "rx_dropped_since_baseline": 0},
    "diagnostic_poller": {"state": "running"},
    "device_performance": {"state": "ok", "warnings": []},
    "ipv6": {"state": "clear"},
    "host_tuning": {"state": "ok", "checks": [], "bad_count": 0},
    "safety_checker": {"state": "running", "phones": ["Ava's phone"]},
}


def _view(**changes):
    view = copy.deepcopy(HEALTHY)
    view.update(changes)
    return view


def _by_area(view):
    return {a["area"]: a for a in health_summary(view, NOW)}


def _incident(ip="192.168.1.200", label=None, started=None, ended=None, end_seen=True):
    return {"target_ip": ip, "target_mac": "aa:bb:cc:dd:ee:01", "device_label": label, "note": None,
            "stalled_sent_count": 1, "resumed_sent_count": None, "started_at": started, "ended_at": ended,
            "end_seen": end_seen}


def test_all_healthy():
    summary = health_summary(_view(), NOW)
    assert {a["tone"] for a in summary} == {"ok"}
    assert [a["area"] for a in summary] == [
        "filtering", "dns", "dns_pinning", "arp_stalls", "report_log", "category_lists", "nic", "poller", "device", "ipv6", "tuning",
        "safety_checker"]
    assert all(a["anchor"] and a["page"] in ("interception", "host") for a in summary)


def _filtering_with_failed(*parts, still_intercepting=None):
    view = _view()
    for part in parts:
        view["interception"][part]["mode"] = "fail_open"
    if "controller" in parts:
        view["interception"]["controller"]["fail_open_reason"] = "worker connection lost"
        view["interception"]["controller"]["still_intercepting"] = still_intercepting
    area = _by_area(view)["filtering"]
    return area["tone"], area["state"], area["items"]


@pytest.mark.parametrize("still_intercepting, state", [
    (False, "nothing_filtered"), (True, "fail_open"), (None, "maybe_unfiltered")])
def test_a_failed_controller_says_what_it_knows_whatever_else_has_failed(still_intercepting, state):
    assert _filtering_with_failed("controller", still_intercepting=still_intercepting) == (
        "bad", state, ["controller", "worker connection lost"])
    assert _filtering_with_failed("controller", "nftables", still_intercepting=still_intercepting) == (
        "bad", state, ["controller", "nftables-manager", "worker connection lost"])


def test_a_router_with_another_address_says_so_whatever_else_is_known():
    view = _view()
    view["interception"]["controller"].update(
        mode="fail_open", still_intercepting=None,
        fail_open_reason="worker fault: reason='gateway_changed' action='generation_rejected'")
    area = _by_area(view)["filtering"]
    assert (area["tone"], area["state"], area["items"][0]) == ("bad", "router_changed", "controller")


def test_the_other_parts_failing_leaves_the_last_rules_in_force():
    assert _filtering_with_failed("nftables") == ("bad", "fail_open", ["nftables-manager"])
    assert _filtering_with_failed("sni_router") == ("bad", "fail_open", ["sni-router"])
    assert _filtering_with_failed("nftables", "sni_router") == (
        "bad", "fail_open", ["nftables-manager", "sni-router"])


def test_a_part_that_stopped_reporting_and_one_that_is_not_running():
    view = _view()
    view["interception"]["sni_router"]["stale"] = True
    area = _by_area(view)["filtering"]
    assert (area["tone"], area["state"], area["items"]) == ("bad", "stale", ["sni-router"])
    assert _by_area(_view(interception=None))["filtering"]["state"] == "not_running"


def test_arp_stalls_ongoing_only_when_recent():
    """An open incident left behind by a controller restart (the VM had 20
    for its gateway, days old) is "no end recorded", not a live outage."""
    live = _by_area(_view(arp_stalls={"detector_enabled": True, "incidents": [
        _incident(label="iPad", started=_iso(minutes=10)), _incident(started=_iso(days=3))]}))["arp_stalls"]
    assert (live["tone"], live["state"], live["items"]) == ("bad", "ongoing", ["iPad (192.168.1.200)"])
    old = _by_area(_view(arp_stalls={"detector_enabled": True, "incidents": [
        _incident(ip="172.16.0.1", started=_iso(days=d)) for d in (1, 2, 3)]}))["arp_stalls"]
    assert (old["tone"], old["state"], old["items"]) == ("warn", "unclosed", ["172.16.0.1"])
    recent = _by_area(_view(arp_stalls={"detector_enabled": True, "incidents": [
        _incident(started=_iso(hours=3), ended=_iso(hours=2))]}))["arp_stalls"]
    assert (recent["tone"], recent["state"]) == ("warn", "recent")
    history = _by_area(_view(arp_stalls={"detector_enabled": True, "incidents": [
        _incident(started=_iso(days=5), ended=_iso(days=5))]}))["arp_stalls"]
    assert (history["tone"], history["state"]) == ("ok", "none")
    # Closed by a controller restart just now: counts from when it started.
    restart = _by_area(_view(arp_stalls={"detector_enabled": True, "incidents": [
        _incident(started=_iso(days=3), ended=_iso(minutes=1), end_seen=False),
        _incident(ip="192.168.1.201", started=_iso(hours=1), ended=_iso(minutes=1), end_seen=False)]}))
    assert (restart["arp_stalls"]["tone"], restart["arp_stalls"]["items"]) == ("warn", ["192.168.1.201"])


def test_tuning_names_the_drifted_settings_and_critical_is_red():
    checks = [{"name": "rp_filter", "ok": False, "critical": False},
              {"name": "ip_forward", "ok": False, "critical": True},
              {"name": "rps", "ok": True, "critical": True}]
    area = _by_area(_view(host_tuning={"state": "drift", "checks": checks, "bad_count": 2}))["tuning"]
    assert (area["tone"], area["count"], area["items"]) == ("bad", 2, ["rp_filter", "ip_forward"])
    checks[1]["critical"] = False
    assert _by_area(_view(host_tuning={"state": "drift", "checks": checks, "bad_count": 2}))["tuning"]["tone"] == "warn"


def test_other_parts():
    area = _by_area(_view(
        dns_pinning={"mode": "report", "stale": False, "total": 5,
                     "counts": {"recorded": 3, "blocked": 1, "expected": 1}},
        nic=_nic(rx_dropped_since_baseline=4, rx_packets_since_baseline=50),
        diagnostic_poller={"state": "stale"},
        device_performance={"state": "warning", "warnings": [{"message": "Disk 95% full", "critical": True}]},
        ipv6={"state": "exposed"},
    ))
    assert {k: (v["tone"], v["state"]) for k, v in area.items()} == {
        "filtering": ("ok", "running"), "dns": ("ok", "running"),
        "dns_pinning": ("warn", "devices_found"), "arp_stalls": ("ok", "none"),
        "report_log": ("ok", "complete"), "category_lists": ("ok", "full"),
        "nic": ("ok", "minor_loss"), "poller": ("bad", "stale"), "device": ("warn", "warning"),
        "ipv6": ("bad", "exposed"), "tuning": ("ok", "ok"),
        "safety_checker": ("ok", "running"),
    }
    assert area["device"]["items"] == ["Disk 95% full"]
    assert area["dns_pinning"]["count"] == 3


def _lists(**over):
    return _by_area(_view(category_lists={**HEALTHY["category_lists"], **over}))["category_lists"]


def test_category_lists_say_they_are_downloading_after_a_restore_then_name_the_empty_ones():
    """internal #356: a restore empties every downloaded list and asks for them
    again. While that download is new, the empty lists are downloading;
    once it has had 15 minutes, or nothing asked, they are empty."""
    downloading = _lists(empty=["Adult", "Gambling"], download_requested_at=_iso(minutes=2))
    assert (downloading["tone"], downloading["state"], downloading["count"], downloading["items"]) == (
        "warn", "downloading", 2, ["Adult", "Gambling"])
    assert (downloading["page"], downloading["anchor"]) == ("interception", "category-lists")
    late = _lists(empty=["Adult"], download_requested_at=_iso(minutes=16))
    assert (late["tone"], late["state"], late["items"]) == ("warn", "empty", ["Adult"])
    unasked = _lists(empty=["Adult"])
    assert (unasked["tone"], unasked["state"]) == ("warn", "empty")


def test_category_lists_are_full_once_every_list_holds_domains_and_off_without_any():
    full = _lists(download_requested_at=_iso(minutes=1))
    assert (full["tone"], full["state"], full["count"]) == ("ok", "full", 18)
    none = _lists(subscriptions=0)
    assert (none["tone"], none["state"]) == ("off", "none")


def test_meta_and_health_carry_the_counts(signed_in):
    meta = signed_in.get("/api/v1/meta").get_json()
    assert meta["health_problems"] == 0  # nothing reporting in the test box: all grey or amber
    assert isinstance(meta["health_warnings"], int)
    summary = signed_in.get("/api/v1/health").get_json()["summary"]
    assert [a["area"] for a in summary][0] == "filtering"


def test_meta_counts_red_and_amber_parts(signed_in, monkeypatch):
    from services import health as health_service

    def fake_summary(view, now=None):
        return [{"tone": t} for t in ("bad", "warn", "warn", "ok", "off")]

    monkeypatch.setattr(health_service, "health_summary", fake_summary)
    meta = signed_in.get("/api/v1/meta").get_json()
    assert (meta["health_problems"], meta["health_warnings"]) == (1, 2)


def test_api_marks_restart_closed_incidents(signed_in):
    import db as common_db

    conn = common_db.get_conn()
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, ended_at, stalled_sent_count, note) "
        "VALUES ('192.168.1.200', 'aa:bb:cc:dd:ee:01', '2026-09-24T20:00:00Z', '2026-09-27T20:00:00Z', 1, ?)",
        (common_db.ARP_STALL_RESTART_NOTE,),
    )
    conn.close()
    incident = signed_in.get("/api/v1/health").get_json()["arp_stalls"]["incidents"][0]
    assert incident["end_seen"] is False


def _nic(**over):
    return {**HEALTHY["nic"], "baseline_set_at": "2026-10-01T00:00:00Z", "rx_missed_errors_since_baseline": 0,
            "rx_dropped_since_baseline": 0, "rx_packets_since_baseline": 0, **over}


def test_nic_is_judged_by_loss_rate_not_by_any_loss():
    """Owner request 2026-10-02: a box forwarding at line rate drops a few
    frames in bursts (~0.02% over a week on production) -- not a fault."""
    def nic(**over):
        return _by_area(_view(nic=_nic(**over)))["nic"]

    burst = nic(rx_missed_errors_since_baseline=8_000, rx_packets_since_baseline=40_000_000)  # 0.02%
    assert (burst["tone"], burst["state"], burst["params"]["rate"]) == ("ok", "minor_loss", "0.02%")
    assert burst["count"] == 8_000 and burst["items"] == []
    look = nic(rx_missed_errors_since_baseline=600, rx_dropped_since_baseline=100, rx_packets_since_baseline=200_000)
    assert (look["tone"], look["state"], look["items"]) == ("warn", "packets_lost", ["enp1s0"])
    assert look["params"] == {"rate": "0.35%", "basis": "since_reset"}
    heavy = nic(rx_missed_errors_since_baseline=5_000, rx_packets_since_baseline=200_000)
    assert (heavy["tone"], heavy["state"], heavy["params"]["rate"]) == ("bad", "heavy_loss", "2.4%")
    assert nic()["state"] == "ok"


def test_nic_rate_needs_enough_traffic_to_judge():
    """30 misses out of 1,000 packets just after a reset is 3%, but far too
    little traffic to call it a problem."""
    small = _by_area(_view(nic=_nic(rx_missed_errors_since_baseline=30, rx_packets_since_baseline=1_000)))["nic"]
    assert (small["tone"], small["state"]) == ("ok", "minor_loss")


def test_nic_falls_back_to_lifetime_counters_without_a_packet_baseline():
    nic = {**HEALTHY["nic"], "baseline_set_at": "2026-10-01T00:00:00Z", "rx_missed_errors_since_baseline": 999,
           "rx_dropped_since_baseline": 0, "rx_packets_since_baseline": None,
           "rx_missed_errors": 30_000, "rx_dropped": 0, "rx_packets": 150_000_000}
    area = _by_area(_view(nic=nic))["nic"]
    assert (area["tone"], area["state"], area["params"]) == ("ok", "minor_loss", {"rate": "0.02%",
                                                                                "basis": "lifetime"})


def test_loss_rate_wording_never_goes_scientific():
    from services.health import format_loss_rate
    assert [format_loss_rate(r) for r in (0.0002, 0.0123, 1e-8, 0.0)] == ["0.02%", "1.2%", "<0.01%", "0%"]


def test_dropped_report_rows_are_worth_a_look_for_a_day_then_only_counted():
    """internal #166: the helpers' log writers drop the oldest rows when their
    queue is full; filtering is unaffected, the Report has gaps."""
    recent = _by_area(_view(report_log={"dropped": 12, "last_dropped_at": _iso(hours=2)}))["report_log"]
    assert (recent["tone"], recent["state"], recent["count"]) == ("warn", "dropping", 12)
    assert (recent["page"], recent["anchor"]) == ("interception", "report-log")

    old = _by_area(_view(report_log={"dropped": 12, "last_dropped_at": _iso(days=3)}))["report_log"]
    assert (old["tone"], old["state"], old["count"]) == ("ok", "dropped_before", 12)


def test_the_health_api_reports_dropped_report_rows(signed_in):
    import access_log_writer
    import db

    conn = db.get_conn()
    try:
        access_log_writer.AccessLogWriter._commit(conn, [], dropped=5)
    finally:
        conn.close()

    body = signed_in.get("/api/v1/health").get_json()
    assert body["report_log"]["dropped"] == 5 and body["report_log"]["last_dropped_at"]
    assert [a["state"] for a in body["summary"] if a["area"] == "report_log"] == ["dropping"]


def test_the_dns_area_follows_the_dns_server_card():
    from services.dns_health import TONES

    def dns(state, **over):
        card = {"state": state, "tone": TONES[state], "skipped_regex_count": 0, "events_dropped": 0,
                "policy_error": None, "alert": None, **over}
        return _by_area(_view(dns=card))["dns"]

    for state, tone in TONES.items():
        area = dns(state, policy_error="rules[2]: bad regex" if state == "policy_error" else None)
        assert (area["tone"], area["state"], area["page"], area["anchor"]) == (tone, state, "interception", "dns")
    assert dns("skipped_regex", skipped_regex_count=4)["count"] == 4
    assert dns("events_dropped", events_dropped=9)["count"] == 9
    assert dns("policy_error", policy_error="rules[2]: bad regex")["items"] == ["rules[2]: bad regex"]
    assert (dns("not_running")["tone"], dns("unreachable")["tone"]) == ("off", "bad")


def test_the_technitium_trouble_alert_is_the_dns_areas_problem_in_its_own_words():
    alert = {"problem": "unreachable", "message": "Technitium isn't working properly: x.",
             "since": _iso(minutes=3)}
    for state in ("running", "unreachable"):
        card = {**HEALTHY["dns"], "state": state, "alert": alert}
        area = _by_area(_view(dns=card))["dns"]
        assert (area["tone"], area["state"], area["params"], area["items"]) == (
            "bad", "technitium_trouble", {"message": alert["message"]}, [])
    assert _by_area(_view())["dns"]["params"] == {}


def test_the_alert_keeps_the_cards_affected_items():
    alert = {"problem": "policy_error", "message": "m", "since": _iso(minutes=3)}
    card = {**HEALTHY["dns"], "state": "policy_error", "tone": "bad", "policy_error": "rules[2]: bad regex",
            "alert": alert}
    area = _by_area(_view(dns=card))["dns"]
    assert (area["state"], area["items"]) == ("technitium_trouble", ["rules[2]: bad regex"])


def test_a_stored_alert_is_not_shown_while_the_controller_that_clears_it_is_down():
    alert = {"problem": "unreachable", "message": "m", "since": _iso(minutes=3)}
    card = {**HEALTHY["dns"], "state": "not_running", "tone": "off", "alert": alert}
    area = _by_area(_view(dns=card))["dns"]
    assert (area["tone"], area["state"]) == ("off", "not_running")


@pytest.mark.parametrize("state, phones, expected", [
    ("running", ["Ava's phone"], ("ok", "running", [])),
    ("stopped", ["Ava's phone"], ("warn", "stopped", ["Ava's phone"])),
    ("left_out", ["Ava's phone", "Ben's phone"], ("warn", "left_out", ["Ava's phone", "Ben's phone"])),
    ("left_out", [], ("off", "not_needed", [])),
])
def test_the_safety_checker_is_worth_a_look_only_while_a_phone_is_scanned(state, phones, expected):
    area = _by_area(_view(safety_checker={"state": state, "phones": phones}))["safety_checker"]
    assert (area["tone"], area["state"], area["items"]) == expected


def test_the_health_api_names_empty_category_lists_and_a_pending_download(signed_in):
    import category_fetch
    import db as common_db

    conn = common_db.get_conn()
    for name, url in (("Adult", "https://example.invalid/a.txt"), ("Gambling", "https://example.invalid/g.txt"),
                      ("Mine", None)):
        conn.execute("INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 0, ?)",
                     (name, url, common_db.now_iso()))
    gambling = conn.execute("SELECT id FROM categories WHERE name = 'Gambling'").fetchone()["id"]
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                 "VALUES (?, 'bet\\.example', 'subscription', ?)", (gambling, common_db.now_iso()))
    category_fetch.request_sync(conn)
    conn.commit()
    conn.close()
    view = signed_in.get("/api/v1/health").get_json()
    lists = view["category_lists"]
    assert lists["empty"] == ["Adult"]
    assert lists["subscriptions"] >= 2
    assert lists["download_requested_at"] is not None
    area = next(a for a in view["summary"] if a["area"] == "category_lists")
    assert (area["state"], area["items"]) == ("downloading", ["Adult"])
