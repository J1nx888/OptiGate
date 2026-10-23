"""GET /api/v1/health and its two actions (the internal planning notes)."""
from __future__ import annotations

import json
import re
import time

import pytest

import db

NOW_ISO = ""  # set per test by fresh_now()


@pytest.fixture(autouse=True)
def fresh_now():
    """The current time per test, not once at import: in a full run these
    tests execute minutes after collection, and a heartbeat that old is
    stale."""
    global NOW_ISO
    NOW_ISO = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _runtime_row(**columns):
    columns = {"mode": "running", "nft_mode": "running", "sni_router_mode": "running",
               "last_healthy_at": NOW_ISO, "last_reported_at": NOW_ISO,
               "nft_last_healthy_at": NOW_ISO, "nft_last_reported_at": NOW_ISO,
               "sni_router_last_healthy_at": NOW_ISO, "sni_router_last_reported_at": NOW_ISO,
               **columns}
    names = ", ".join(columns)
    _exec(f"INSERT INTO interception_runtime (singleton_id, {names}) VALUES (1, {', '.join('?' * len(columns))})",
          tuple(columns.values()))


def _set(key, value):
    conn = db.get_conn()
    try:
        db.set_setting(conn, key, value)
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def no_host_files(monkeypatch, tmp_path):
    """The host-poller report files live in a temp dir (absent by default)."""
    import device_performance, diagnostic_poller_status, host_tuning_status, ipv6_watch, nic_health
    monkeypatch.setattr(diagnostic_poller_status, "HEARTBEAT_PATH", tmp_path / "heartbeat")
    monkeypatch.setattr(device_performance, "DEVICE_PATH", tmp_path / "device")
    monkeypatch.setattr(ipv6_watch, "STATE_PATH", tmp_path / "ipv6")
    monkeypatch.setattr(host_tuning_status, "TUNING_PATH", tmp_path / "tuning")
    monkeypatch.setattr(nic_health, "nic_load_status", lambda: {"available": False, "interface": None})
    return tmp_path


def _health(client, **kwargs):
    resp = client.get("/api/v1/health", **kwargs)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def test_no_runtime_row_means_the_not_running_card(signed_in):
    assert _health(signed_in)["interception"] is None


def test_healthy_subsystems(signed_in):
    _runtime_row(applied_generation=812)
    body = _health(signed_in)["interception"]
    controller = body["controller"]
    assert controller["mode"] == "running" and controller["stale"] is False and controller["up"] is True
    assert controller["badge"] == "allowed"
    assert controller["applied_generation"] == 812
    assert controller["toggle_command"] == "docker compose stop controller arp-worker"
    assert body["nftables"]["toggle_command"] == "docker compose stop nftables-manager"


def test_fail_open_is_up_with_its_reason(signed_in):
    _runtime_row(mode="fail_open", fail_open_reason="arp-worker unreachable")
    controller = _health(signed_in)["interception"]["controller"]
    assert controller["mode"] == "fail_open" and controller["up"] is True
    assert controller["badge"] == "blocked"
    assert controller["fail_open_reason"] == "arp-worker unreachable"


def test_a_stale_report_is_flagged_and_counts_as_down(signed_in):
    old = db.iso_secs_ago(120)
    _runtime_row(last_healthy_at=old, last_reported_at=old)
    controller = _health(signed_in)["interception"]["controller"]
    assert controller["stale"] is True and controller["badge"] == "pending"
    assert controller["up"] is False
    assert controller["toggle_command"] == "docker compose up -d controller arp-worker"


def test_meta_raises_the_sidebar_alarm_for_a_stale_report_too(signed_in):
    assert signed_in.get("/api/v1/meta").get_json()["interception_down"] is False  # no row
    old = db.iso_secs_ago(60)
    _runtime_row(last_healthy_at=old, last_reported_at=old)
    assert signed_in.get("/api/v1/meta").get_json()["interception_down"] is True


def test_sni_router_goes_stale_after_90_seconds_not_30(signed_in):
    sixty = db.iso_secs_ago(60)
    _runtime_row(sni_router_last_healthy_at=sixty, sni_router_last_reported_at=sixty,
                 last_healthy_at=sixty, last_reported_at=sixty)
    body = _health(signed_in)["interception"]
    assert body["controller"]["stale"] is True   # 30 s threshold
    assert body["sni_router"]["stale"] is False  # 90 s threshold


def test_relay_problem_only_while_running_and_fresh(signed_in):
    _set("sni_router_relay_problem", "connect: connection refused")
    _runtime_row()
    assert _health(signed_in)["interception"]["sni_router"]["relay_problem"] == "connect: connection refused"
    stale = db.iso_secs_ago(300)
    _exec("UPDATE interception_runtime SET sni_router_last_healthy_at = ?, sni_router_last_reported_at = ?",
          (stale, stale))
    assert _health(signed_in)["interception"]["sni_router"]["relay_problem"] is None


def test_stats_url_uses_the_host_the_browser_used(api_app, signed_in):
    # The test client's cookie jar is per host (and overrides a Cookie
    # header), so use a jar-less client and send the session explicitly.
    token = signed_in.client.get_cookie("og_session").value
    plain = api_app.test_client(use_cookies=False)
    body = _health(plain, base_url="https://192.168.1.200:8787",
                   headers={"Cookie": f"og_session={token}"})
    assert body["sni_router_extras"]["stats_url"] == "http://192.168.1.200:8404/haproxy-stats"


def test_dns_pinning_toggle_and_validation(signed_in):
    resp = signed_in.post("/api/v1/health/dns-pinning", json={"mode": "report"})
    assert resp.status_code == 200 and resp.get_json()["notice"]["code"] == "health.dns_pinning.on"
    assert _health(signed_in)["dns_pinning"]["mode"] == "report"
    resp = signed_in.post("/api/v1/health/dns-pinning", json={"mode": "off"})
    assert resp.get_json()["notice"]["code"] == "health.dns_pinning.off"
    resp = signed_in.post("/api/v1/health/dns-pinning", json={"mode": "block"})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "health.dns_pinning.unknown_mode"
    assert resp.get_json()["error"]["field"] == "mode"


def test_dns_pinning_rows_join_the_device_name(signed_in):
    from api_factories import make_device
    device_id = make_device(mac="aa:bb:cc:dd:ee:40", label="Alex's iPad")
    _exec("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, source, first_seen_at, last_seen_at, active) "
          "VALUES (?, 'aa:bb:cc:dd:ee:40', '192.168.1.40', 'rtnetlink', ?, ?, 1)", (device_id, NOW_ISO, NOW_ISO))
    _exec("INSERT INTO dns_unpinned (device_ip, dst_ip, proto, dport, attempts, expires_in_s, observed_at) "
          "VALUES ('192.168.1.40', '142.250.1.1', 'tcp', 443, 3, 86000, ?)", (NOW_ISO,))
    _set("dns_pinning_status", json.dumps({"at": NOW_ISO, "learner_alive": True, "addresses": 1520, "replies": 8800}))
    pin = _health(signed_in)["dns_pinning"]
    assert pin["total"] == 1 and pin["shown_limit"] == 50
    assert pin["status"] == {"at": NOW_ISO, "learner_alive": True, "addresses": 1520, "replies": 8800,
                             "snapshot_error": None}
    assert pin["rows"][0]["device_id"] == device_id
    assert pin["rows"][0]["device_name"] == "Alex's iPad"
    assert pin["rows"][0]["traffic"] == "HTTPS"


def test_nic_baseline_needs_a_nic(signed_in):
    resp = signed_in.post("/api/v1/health/nic-baseline")
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "health.nic.unavailable"


def test_nic_baseline_is_written(signed_in, monkeypatch):
    import nic_health
    monkeypatch.setattr(nic_health, "nic_load_status", lambda: {
        "available": True, "interface": "enp1s0", "rps_enabled": True, "rx_missed_errors": 4, "rx_dropped": 9,
        "rx_packets": 1_000,
    })
    resp = signed_in.post("/api/v1/health/nic-baseline")
    assert resp.get_json()["notice"] == {"code": "health.nic.reset", "text": "NIC counters reset for enp1s0.",
                                         "params": {"interface": "enp1s0"}, "level": "success"}
    nic = _health(signed_in)["nic"]
    assert nic["available"] is True and nic["baseline_set_at"].endswith("Z")
    assert nic["rx_missed_errors_since_baseline"] == 0
    # The reset records the packet count too, so the loss rate counts from it.
    assert nic["rx_packets_since_baseline"] == 0
    assert nic["loss"] == {"lost": 0, "packets": 0, "rate": None, "basis": "since_reset"}


def test_health_actions_need_the_csrf_token(signed_in):
    assert signed_in.client.post("/api/v1/health/dns-pinning", json={"mode": "report"}).status_code == 403
    assert signed_in.client.post("/api/v1/health/nic-baseline", json={}).status_code == 403


def test_health_needs_a_session(api_client):
    assert api_client.get("/api/v1/health").status_code == 401


def _write_host_reports(tmp):
    epoch = time.time()
    (tmp / "heartbeat").write_text(f"{epoch} {NOW_ISO} enp1s0\n", encoding="utf-8")
    (tmp / "device").write_text(
        f"{epoch} {NOW_ISO}\nuptime\t90000\nload\t0.5\t0.4\t0.3\ncpu\t4\t7\t1\n"
        "mem\t8000000\t500000\t2000000\t500000\n"
        "temp\tacpitz\ttemp1\t95000\t100000\t0\t0\ndisk\t/\t100\t95\t5\n"
        "nic\tenp1s0\tup\t1000\tfull\t1000\t2000\t10\t20\n", encoding="utf-8")
    (tmp / "ipv6").write_text(
        f"{epoch} {NOW_ISO} enp1s0\nsolicit\t{int(epoch)}\tok\n"
        f"router\tfe80::1\taa:bb:cc:dd:ee:ff\t1800\t0\t0\t{int(epoch)}\t{int(epoch)}\t3\n"
        "prefix\tfe80::1\t2001:db8::/64\t1\t1\t86400\t14400\n", encoding="utf-8")
    (tmp / "tuning").write_text(
        f"{epoch} {NOW_ISO}\nnet.netfilter.nf_conntrack_tcp_be_liberal 1 0 BAD\n", encoding="utf-8")


def test_every_timestamp_in_the_response_is_utc_iso(signed_in, no_host_files, monkeypatch):
    _runtime_row()
    _set("dns_pinning_status", json.dumps({"at": NOW_ISO, "learner_alive": True, "addresses": 1, "replies": 1}))
    _exec("INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, ended_at, stalled_sent_count) "
          "VALUES ('192.168.1.9', 'aa:bb:cc:dd:ee:09', '2026-09-24T20:00:00Z', ?, 5)", (NOW_ISO,))
    _write_host_reports(no_host_files)
    body = _health(signed_in)
    assert body["device_performance"]["state"] == "warning"
    assert body["ipv6"]["state"] == "exposed"
    assert body["host_tuning"] == {**body["host_tuning"], "state": "drift", "bad_count": 1}
    assert body["arp_stalls"]["incidents"][0]["started_at"] == "2026-09-24T20:00:00Z"

    seen = []

    def walk(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            seen.append(key)
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value), f"{key}: {value}"

    walk(body)
    for key in ("last_healthy_at", "at", "started_at", "ended_at", "last_heartbeat", "checked_at", "last_seen"):
        assert key in seen, f"no {key} checked"


def test_no_secret_leaves_through_health(signed_in):
    _set("adguard_password", "hunter2-secret")
    text = signed_in.get("/api/v1/health").get_data(as_text=True)
    assert "hunter2-secret" not in text
