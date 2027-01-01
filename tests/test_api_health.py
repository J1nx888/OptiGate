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
    """The host-poller report files and the DNS server's files live in a temp
    dir (absent by default)."""
    import device_performance, diagnostic_poller_status, host_tuning_status, ipv6_watch, nic_health
    from services import dns_health
    (tmp_path / "dns").mkdir()
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path / "dns"))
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


def test_the_site_rules_left_out_are_shown(signed_in):
    _runtime_row()
    assert _health(signed_in)["interception"]["sni_router"]["left_out_rules"] is None
    _set("sni_router_left_out_rules", "Site rules OptiGate can't use")
    assert _health(signed_in)["interception"]["sni_router"]["left_out_rules"] == "Site rules OptiGate can't use"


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
    _set("yt_api_key", "hunter2-secret")
    text = signed_in.get("/api/v1/health").get_data(as_text=True)
    assert "hunter2-secret" not in text


def _technitium(monkeypatch, directory):
    from technitium_fakes import FakeTechnitiumApi, use_token
    use_token(monkeypatch, directory)
    return FakeTechnitiumApi().install(monkeypatch)


def _healthy_dns_server(monkeypatch, directory):
    """Technitium answering and the DNS App's fresh report with the newest policy in force."""
    api = _technitium(monkeypatch, directory)
    dns_dir = directory / "dns"
    (dns_dir / "status.json").write_text(json.dumps({
        "schema": 1, "at": NOW_ISO, "started_at": NOW_ISO, "plugin_version": "1.0.0", "policy_version": "a" * 64,
        "policy_generated_at": NOW_ISO, "policy_error": None, "counters": {"queries": 3}, "sets": [],
        "skipped_regex": [], "events_written": 1, "events_dropped": 0,
    }), encoding="utf-8")
    (dns_dir / "policy.json").write_text("{}", encoding="utf-8")
    _set("dns_policy_version", "a" * 64)
    return api


def test_the_dns_server_card_and_its_overview_area(signed_in, no_host_files, monkeypatch):
    _runtime_row()
    api = _healthy_dns_server(monkeypatch, no_host_files)

    body = _health(signed_in)

    dns = {key: body["dns"][key] for key in ("state", "configured", "technitium_reachable", "status", "policy_applied")}
    assert dns == {"state": "running", "configured": True, "technitium_reachable": True, "status": "fresh",
                   "policy_applied": True}
    area = next(a for a in body["summary"] if a["area"] == "dns")
    assert (area["tone"], area["page"], area["anchor"]) == ("ok", "interception", "dns")
    assert api.paths() == ["/api/dnsClient/healthCheck"]


def test_the_technitium_trouble_alert_is_a_health_problem(signed_in, no_host_files, monkeypatch):
    """Armed always since AdGuard was removed (16b): the controller's alert turns the dns area red with its
    own text, and the sidebar counts it."""
    import technitium_alert
    _runtime_row()
    _healthy_dns_server(monkeypatch, no_host_files)
    before = signed_in.get("/api/v1/meta").get_json()["health_problems"]
    message = "Technitium isn't working properly: Technitium isn't answering."
    _set(technitium_alert.ALERT_SETTING, json.dumps({"problem": "unreachable", "message": message,
                                                      "since": "2026-11-14T12:00:00Z"}))
    body = _health(signed_in)
    area = next(a for a in body["summary"] if a["area"] == "dns")
    assert (area["tone"], area["state"], area["params"]) == ("bad", "technitium_trouble", {"message": message})
    assert "dns_server" not in body and all(a["area"] != "devices_dns" for a in body["summary"])
    assert signed_in.get("/api/v1/meta").get_json()["health_problems"] == before + 1


def test_meta_never_asks_technitium(signed_in, monkeypatch, tmp_path):
    """docs/dashboard/api.md: GET /meta must stay free of network calls."""
    api = _technitium(monkeypatch, tmp_path)
    assert signed_in.get("/api/v1/meta").status_code == 200
    assert api.requests == []


# ---- One page's cards (internal #463) ----

def test_each_health_page_gets_only_what_it_shows(signed_in, no_host_files, monkeypatch):
    _runtime_row()
    _healthy_dns_server(monkeypatch, no_host_files)
    full = _health(signed_in)

    overview = _health(signed_in, query_string={"page": "overview"})
    interception = _health(signed_in, query_string={"page": "interception"})
    host = _health(signed_in, query_string={"page": "host"})

    assert set(overview) == {"summary", "interception_off"}
    assert {"interception", "dns", "sni_router_extras", "category_lists"} <= set(interception)
    assert not {"nic", "nic_live", "host_tuning", "summary"} & set(interception)
    assert {"nic", "nic_live", "thresholds", "host_tuning"} <= set(host)
    assert not {"interception", "dns", "sni_router_extras", "summary"} & set(host)
    assert interception["dns"] == full["dns"] and host["nic_live"] == full["nic_live"]
    assert overview["summary"] == full["summary"]


@pytest.mark.parametrize("page, asks", [("overview", True), ("interception", True), ("host", False)])
def test_only_the_pages_showing_the_dns_server_ask_technitium(signed_in, no_host_files, monkeypatch, page, asks):
    api = _healthy_dns_server(monkeypatch, no_host_files)

    _health(signed_in, query_string={"page": page})

    assert bool(api.requests) is asks


def test_only_the_host_page_reads_the_network_cards_chart(signed_in, monkeypatch):
    from services.nic_live import NicLiveMonitor
    charts = []
    monkeypatch.setattr(NicLiveMonitor, "view", lambda self: charts.append(1) or {"on": False})

    _health(signed_in, query_string={"page": "interception"})
    _health(signed_in, query_string={"page": "overview"})
    assert charts == []
    _health(signed_in, query_string={"page": "host"})
    assert charts == [1]


def test_an_unknown_health_page_is_refused(signed_in):
    resp = signed_in.get("/api/v1/health", query_string={"page": "settings"})

    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "health.unknown_page"


def test_the_technitium_token_never_leaves_through_health_or_the_report(signed_in, monkeypatch, tmp_path):
    from technitium_fakes import TOKEN
    _technitium(monkeypatch, tmp_path)
    for url in ("/api/v1/health", "/api/v1/report/dns-activity", "/api/v1/meta"):
        assert TOKEN not in signed_in.get(url).get_data(as_text=True), url


# ---- Interception turned off from the dashboard (internal #142) ----

def _turn_off(client, duration="15m", admin_password=None):
    from conftest import API_ADMIN_PASSWORD
    return client.post("/api/v1/health/interception/off", json={
        "duration": duration,
        "admin_password": API_ADMIN_PASSWORD if admin_password is None else admin_password,
    })


def _interception_events():
    conn = db.get_conn()
    try:
        return [(r["severity"], r["message"]) for r in conn.execute(
            "SELECT severity, message FROM system_events WHERE source = 'interception' ORDER BY id")]
    finally:
        conn.close()


@pytest.mark.parametrize("duration, minutes", [("15m", 15), ("1h", 60), ("until_on", None)])
def test_turning_interception_off_needs_the_password_and_shows_everywhere(signed_in, duration, minutes):
    from datetime import datetime, timedelta, timezone
    _runtime_row()
    resp = _turn_off(signed_in, duration)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["notice"]["code"] == f"health.interception.off_{duration}"

    off = _health(signed_in)["interception_off"]
    assert off["by"] == "admin" and off["unreadable"] is False
    at = datetime.strptime(off["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert abs((at - datetime.now(timezone.utc)).total_seconds()) < 60
    if minutes is None:
        assert off["until"] is None
    else:
        until = datetime.strptime(off["until"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        assert until - at == timedelta(minutes=minutes)
    # Every page's banner reads it from /meta.
    assert signed_in.get("/api/v1/meta").get_json()["interception_off"] == off
    assert _health(signed_in, query_string={"page": "overview"})["interception_off"] == off
    assert _interception_events()[0][1].startswith("Interception turned off by admin from 127.0.0.1, until ")


def test_turning_interception_off_with_a_wrong_password_changes_nothing(signed_in):
    for wrong in ("", "not-it"):
        resp = _turn_off(signed_in, admin_password=wrong)
        assert resp.status_code == 403
        error = resp.get_json()["error"]
        assert (error["code"], error["field"]) == ("health.interception.wrong_password", "admin_password")
    assert _health(signed_in)["interception_off"] is None
    assert _interception_events() == [
        ("error", "Turning interception off refused: wrong admin password from 127.0.0.1.")]
    # Still signed in: it was the confirmation that failed, not the session.
    assert signed_in.get("/api/v1/meta").status_code == 200


def test_wrong_passwords_for_turning_off_are_rate_limited_like_the_login(signed_in):
    for _ in range(5):
        assert _turn_off(signed_in, admin_password="guess").status_code == 403
    resp = _turn_off(signed_in)  # even the right one now waits
    assert resp.status_code == 429 and resp.get_json()["error"]["code"] == "auth.rate_limited"
    assert _health(signed_in)["interception_off"] is None


def test_an_unknown_duration_is_refused_before_the_password_is_checked(signed_in):
    resp = _turn_off(signed_in, duration="forever", admin_password="wrong")
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "health.interception.unknown_duration"
    assert _interception_events() == []


def test_turning_interception_back_on_needs_no_password(signed_in):
    _turn_off(signed_in, "until_on")
    resp = signed_in.post("/api/v1/health/interception/on", json={})
    assert resp.get_json()["notice"]["code"] == "health.interception.on"
    assert _health(signed_in)["interception_off"] is None
    assert _interception_events()[-1] == ("recovery", "Interception turned back on by admin from 127.0.0.1.")
    resp = signed_in.post("/api/v1/health/interception/on", json={})
    assert resp.get_json()["notice"]["code"] == "health.interception.already_on"


def test_interception_off_and_on_need_the_csrf_token(signed_in):
    from conftest import API_ADMIN_PASSWORD
    body = {"duration": "15m", "admin_password": API_ADMIN_PASSWORD}
    assert signed_in.client.post("/api/v1/health/interception/off", json=body).status_code == 403
    assert signed_in.client.post("/api/v1/health/interception/on", json={}).status_code == 403
    assert _health(signed_in)["interception_off"] is None


def test_an_unreadable_off_shows_as_off_and_turning_on_clears_it(signed_in):
    _set("interception_off", "not json")
    assert _health(signed_in)["interception_off"] == {"at": None, "until": None, "by": None, "unreadable": True}
    signed_in.post("/api/v1/health/interception/on", json={})
    assert _health(signed_in)["interception_off"] is None


def test_overview_says_interception_is_turned_off_not_degraded(signed_in, no_host_files, monkeypatch):
    # nftables-manager reports stopped while it stands down; the DNS server's own area is fine.
    _runtime_row(nft_mode="stopped")
    _healthy_dns_server(monkeypatch, no_host_files)
    _turn_off(signed_in)
    filtering = next(a for a in _health(signed_in)["summary"] if a["area"] == "filtering")
    assert (filtering["tone"], filtering["state"]) == ("warn", "turned_off")
    meta = signed_in.get("/api/v1/meta").get_json()
    assert meta["interception_down"] is False and meta["health_problems"] == 0


def test_a_stale_controller_outranks_turned_off_on_the_overview(signed_in):
    """A timed off only ends if the controller is running to end it."""
    old = db.iso_secs_ago(120)
    _runtime_row(last_healthy_at=old, last_reported_at=old)
    _turn_off(signed_in)
    filtering = next(a for a in _health(signed_in)["summary"] if a["area"] == "filtering")
    assert (filtering["tone"], filtering["state"]) == ("bad", "stale")
