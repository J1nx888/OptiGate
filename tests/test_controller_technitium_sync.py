"""controller/technitium_sync.py: the settings OptiGate enforces on
Technitium (DesiredTechnitiumSettings), comparing them with what
settings/get reports (SettingsDiff), the cycle that sends only what differs
and the web-service keys last (TechnitiumSettingsSync), the dns_server event
when the API listens beyond 127.0.0.1 (ApiBindWatch), the dns_server
events about the DNS server itself (DnsServerWatch), run_loop(), and
controller/main.py's wiring of the loop, which reads Technitium's API
token from a file, never from its environment."""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

import db
import main as controller_main
import technitium_sync
from dns_resolver import ResolverSettings
from technitium_client import MISSING_TOKEN, TechnitiumClient, TechnitiumError
from technitium_sync import (
    ApiBindWatch, DesiredTechnitiumSettings, DnsServerWatch, SettingsDiff, TechnitiumPorts, TechnitiumSettingsSync,
)

QUAD9_DOH = "https://dns10.quad9.net/dns-query (9.9.9.10)"
_LIST_KEYS = ("dnsServerLocalEndPoints", "webServiceLocalAddresses", "forwarders", "blockListUrls")


def _v15_settings(**changes) -> dict:
    """The keys OptiGate enforces, shaped as Technitium 15.6's settings/get
    reports them, already as OptiGate wants them (DNS_PORT 5356, defaults)."""
    settings = {
        "dnsServerLocalEndPoints": ["0.0.0.0:5356", "127.0.0.153:53"],
        "dnsServerEnableCheckForUpdate": False,
        "dnsAppsEnableAutomaticUpdate": False,
        "dnssecValidation": True,
        "eDnsClientSubnet": False,
        "webServiceLocalAddresses": ["127.0.0.1"],
        "webServiceHttpPort": 5380,
        "webServiceEnableTls": False,
        "enableDnsOverUdpProxy": False,
        "enableDnsOverTcpProxy": False,
        "enableDnsOverHttp": False,
        "enableDnsOverTls": False,
        "enableDnsOverHttps": False,
        "enableDnsOverHttp3": False,
        "enableDnsOverQuic": False,
        "recursion": "AllowOnlyForPrivateNetworks",
        "qnameMinimization": True,
        "saveCache": True,
        "serveStale": True,
        "cacheMaximumEntries": 100000,
        "enableBlocking": False,
        "allowTxtBlockingReport": False,
        "blockListUrls": None,
        "forwarders": [QUAD9_DOH],
        "forwarderProtocol": "Https",
        "logQueries": False,
        "loggingType": "Console",
        "maxStatFileDays": 30,
        "qpmPrefixLimitsIPv4": [],
        "qpmPrefixLimitsIPv6": [],
        "version": "15.6",
    }
    settings.update(changes)
    return settings


def _as_reported(key: str, value: str) -> object:
    """A settings/set value the way settings/get reports it afterwards."""
    if key in ("forwarders", "blockListUrls") and value == "false":
        return None
    if key in ("qpmPrefixLimitsIPv4", "qpmPrefixLimitsIPv6") and value == "false":
        return []
    if key in _LIST_KEYS:
        return value.split(",")
    if value in ("true", "false"):
        return value == "true"
    return int(value) if value.isdigit() else value


class _FakeTechnitium:
    """Stands in for TechnitiumClient: settings/get and settings/set over a
    dict. Keys in `ignored` are accepted but never change."""

    def __init__(self, settings: dict, ignored: frozenset[str] = frozenset()) -> None:
        self.settings = settings
        self.ignored = ignored
        self.sets: list[dict[str, str]] = []

    def health_check(self) -> dict:
        return {"server": "optigate-dns", "status": "ok"}

    def get_settings(self) -> dict:
        return copy.deepcopy(self.settings)

    def set_settings(self, params: dict[str, str]) -> dict:
        self.sets.append(dict(params))
        for key, value in params.items():
            if key not in self.ignored:
                self.settings[key] = _as_reported(key, value)
        return copy.deepcopy(self.settings)


def _sync(conn, fake, listening=None) -> TechnitiumSettingsSync:
    """`listening`: what the API port is actually bound to (default: 127.0.0.1)."""
    bound = ["127.0.0.1"] if listening is None else listening
    return TechnitiumSettingsSync(conn, fake, ApiBindWatch(conn, listen_addresses=lambda port: bound),
                                  TechnitiumPorts(dns=5356, api=5380))


def _events(conn) -> list[tuple[str, str, str]]:
    return [tuple(row) for row in conn.execute("SELECT source, severity, message FROM system_events ORDER BY id")]


def _run_main(monkeypatch, *flags: str) -> dict:
    """controller/main.py main() with ControlLoop replaced; returns its options as a dict."""
    captured: dict = {}

    class FakeLoop:
        def __init__(self, options, provider, health_conn, policy_conn):
            captured.update(vars(options))
            health_conn.close()

        def run(self):
            pass

    monkeypatch.setattr(controller_main, "ControlLoop", FakeLoop)
    assert controller_main.main([
        f"--db-path={db.DB_PATH}", "--gateway-ip=192.0.2.1", "--gateway-mac=aa:bb:cc:dd:ee:01", *flags,
    ]) == 0
    return captured


def test_desired_settings_from_the_defaults():
    assert DesiredTechnitiumSettings(ResolverSettings.defaults(), TechnitiumPorts(dns=5356, api=5380)).params() == {
        "webServiceEnableTls": "false",
        "enableDnsOverHttp": "false",
        "enableDnsOverTls": "false",
        "enableDnsOverHttps": "false",
        "enableDnsOverHttp3": "false",
        "enableDnsOverQuic": "false",
        "enableDnsOverUdpProxy": "false",
        "enableDnsOverTcpProxy": "false",
        "recursion": "AllowOnlyForPrivateNetworks",
        "enableBlocking": "false",
        "allowTxtBlockingReport": "false",
        "blockListUrls": "false",
        "eDnsClientSubnet": "false",
        "qnameMinimization": "true",
        "serveStale": "true",
        "saveCache": "true",
        "cacheMaximumEntries": "100000",
        "logQueries": "false",
        "loggingType": "Console",
        "maxStatFileDays": "30",
        "dnsAppsEnableAutomaticUpdate": "false",
        "dnsServerEnableCheckForUpdate": "false",
        "qpmPrefixLimitsIPv4": "false",
        "qpmPrefixLimitsIPv6": "false",
        "dnsServerLocalEndPoints": "0.0.0.0:5356,127.0.0.153:53",
        "webServiceLocalAddresses": "127.0.0.1",
        "webServiceHttpPort": "5380",
        "forwarders": QUAD9_DOH,
        "forwarderProtocol": "Https",
        "dnssecValidation": "true",
    }


def test_desired_settings_follow_the_stored_resolver_choice(conn):
    ResolverSettings("recursive", [], "Https", False).save(conn)
    conn.commit()
    params = DesiredTechnitiumSettings(ResolverSettings.load(conn), TechnitiumPorts(dns=5356, api=5380)).params()
    assert params["forwarders"] == "false"
    assert "forwarderProtocol" not in params
    assert params["dnssecValidation"] == "false"


def test_the_ports_reject_a_port_out_of_range():
    with pytest.raises(ValueError):
        TechnitiumPorts(dns=0, api=5380)
    with pytest.raises(ValueError):
        TechnitiumPorts(dns=5356, api=70000)


def test_dns_endpoints_include_the_box_resolver():
    """Squid's dns_nameservers and destination_check ask 127.0.0.153:53
    (dns_layout.BOX_RESOLVER), whatever DNS_PORT is."""
    desired = DesiredTechnitiumSettings(ResolverSettings.defaults(), TechnitiumPorts(dns=5354, api=5380))
    assert desired.dns_endpoints() == ("0.0.0.0:5354", "127.0.0.153:53")


def test_a_matching_technitium_gets_no_write(conn):
    fake = _FakeTechnitium(_v15_settings())
    assert _sync(conn, fake).sync_once() == []
    assert fake.sets == []
    assert _events(conn) == []


def test_only_the_keys_that_differ_are_sent(conn):
    fake = _FakeTechnitium(_v15_settings(logQueries=True, cacheMaximumEntries=10000, enableDnsOverHttp3=True))
    assert _sync(conn, fake).sync_once() == ["enableDnsOverHttp3", "cacheMaximumEntries", "logQueries"]
    assert fake.sets == [{"enableDnsOverHttp3": "false", "cacheMaximumEntries": "100000", "logQueries": "false"}]


def test_web_service_keys_are_sent_last_in_their_own_call(conn):
    """Changing them restarts Technitium's web service two seconds after it
    answers, so nothing may follow them in the same cycle."""
    fake = _FakeTechnitium(_v15_settings(webServiceEnableTls=True, logQueries=True))
    assert _sync(conn, fake).sync_once() == ["logQueries", "webServiceEnableTls"]
    assert fake.sets == [{"logQueries": "false"}, {"webServiceEnableTls": "false"}]


def test_a_changed_protocol_resends_the_forwarders_with_it(conn):
    """Technitium reads forwarderProtocol only together with forwarders and
    assumes Udp without it."""
    fake = _FakeTechnitium(_v15_settings(forwarderProtocol="Udp"))
    _sync(conn, fake).sync_once()
    assert fake.sets == [{"forwarders": QUAD9_DOH, "forwarderProtocol": "Https"}]


def test_listener_lists_compare_in_any_order():
    desired = {"dnsServerLocalEndPoints": "0.0.0.0:5356,127.0.0.153:53"}
    actual = {"dnsServerLocalEndPoints": ["127.0.0.153:53", "0.0.0.0:5356"]}
    assert SettingsDiff(desired, actual).changed_keys() == []


def test_an_install_without_the_box_listener_gets_it(conn):
    """An install whose first start predates the box listener has only the
    devices' listener; one cycle adds the other."""
    fake = _FakeTechnitium(_v15_settings(dnsServerLocalEndPoints=["0.0.0.0:5356"]))
    assert _sync(conn, fake).sync_once() == ["dnsServerLocalEndPoints"]
    assert fake.sets == [{"dnsServerLocalEndPoints": "0.0.0.0:5356,127.0.0.153:53"}]


def test_null_and_empty_lists_read_as_false():
    desired = {"blockListUrls": "false", "forwarders": "false"}
    assert SettingsDiff(desired, {"blockListUrls": None, "forwarders": None}).changed_keys() == []
    assert SettingsDiff(desired, {"blockListUrls": [], "forwarders": ["9.9.9.9"]}).changed_keys() == ["forwarders"]


def test_technitiums_default_rate_limits_are_cleared_once(conn):
    """A fresh Technitium limits each address to 600 queries a minute and
    each /24 to 6,000; OptiGate clears both lists, then leaves them alone."""
    fake = _FakeTechnitium(_v15_settings(
        qpmPrefixLimitsIPv4=[{"prefix": 32, "udpLimit": 600, "tcpLimit": 600},
                             {"prefix": 24, "udpLimit": 6000, "tcpLimit": 6000}],
        qpmPrefixLimitsIPv6=[{"prefix": 128, "udpLimit": 600, "tcpLimit": 600},
                             {"prefix": 64, "udpLimit": 1200, "tcpLimit": 1200},
                             {"prefix": 56, "udpLimit": 6000, "tcpLimit": 6000}],
    ))
    sync = _sync(conn, fake)
    assert sync.sync_once() == ["qpmPrefixLimitsIPv4", "qpmPrefixLimitsIPv6"]
    assert fake.sets == [{"qpmPrefixLimitsIPv4": "false", "qpmPrefixLimitsIPv6": "false"}]
    assert sync.sync_once() == []


def test_a_setting_technitium_does_not_report_fails_the_cycle_before_any_write(conn):
    settings = _v15_settings(logQueries=True)
    del settings["enableDnsOverHttp3"]
    fake = _FakeTechnitium(settings)
    with pytest.raises(TechnitiumError, match="enableDnsOverHttp3"):
        _sync(conn, fake).sync_once()
    assert fake.sets == []


def test_an_api_bound_beyond_loopback_is_set_back_and_logged_once(conn):
    fake = _FakeTechnitium(_v15_settings(webServiceLocalAddresses=["0.0.0.0"]),
                           ignored=frozenset({"webServiceLocalAddresses"}))
    sync = _sync(conn, fake)
    assert sync.sync_once() == ["webServiceLocalAddresses"]
    assert sync.sync_once() == ["webServiceLocalAddresses"]
    assert fake.sets == [{"webServiceLocalAddresses": "127.0.0.1"}] * 2
    assert _events(conn) == [
        ("dns_server", "error", "Technitium's API was listening on 0.0.0.0; set back to 127.0.0.1"),
    ]


def test_the_bind_event_recovers_when_the_api_is_back_on_loopback(conn):
    fake = _FakeTechnitium(_v15_settings(webServiceLocalAddresses=["[::]"]))
    sync = _sync(conn, fake)
    sync.sync_once()
    assert sync.sync_once() == []
    assert _events(conn) == [
        ("dns_server", "error", "Technitium's API was listening on [::]; set back to 127.0.0.1"),
        ("dns_server", "recovery", "Technitium's API listens on 127.0.0.1 only again"),
    ]


def test_the_bind_check_reads_the_listeners_on_the_api_port(conn):
    asked = []

    def listening(port):
        asked.append(port)
        return ["127.0.0.1"]

    sync = TechnitiumSettingsSync(conn, _FakeTechnitium(_v15_settings()), ApiBindWatch(conn, listening),
                                  TechnitiumPorts(dns=5356, api=5380))
    sync.sync_once()

    assert asked == [5380]


def test_run_loop_applies_settings_on_its_own_thread(conn, tmp_path, wait_until):
    fake = _FakeTechnitium(_v15_settings(logQueries=True))
    task = technitium_sync.run_loop(0.02, fake, 5356, 5380, dns_dir=str(tmp_path))
    try:
        assert wait_until(lambda: fake.sets)
    finally:
        task.stop()
    assert fake.sets[0] == {"logQueries": "false"}


def test_run_loop_reports_a_failed_cycle_through_on_error(conn, tmp_path, wait_until):
    class _Down:
        def health_check(self):
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/dnsClient/healthCheck: refused")

        def get_settings(self):
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/settings/get: refused")

    errors: list[Exception] = []
    task = technitium_sync.run_loop(0.02, _Down(), 5356, 5380, on_error=errors.append, dns_dir=str(tmp_path))
    try:
        assert wait_until(lambda: errors)
    finally:
        task.stop()
    assert isinstance(errors[0], TechnitiumError)


def test_main_starts_the_technitium_sync_even_before_the_token_file_exists(conn, monkeypatch, tmp_path):
    """On a new install the controller can start before Technitium writes
    the token; the loop starts anyway and each cycle fails closed until the
    file appears, instead of staying off until a restart."""
    token_file = tmp_path / "api-token"
    run_kwargs = _run_main(monkeypatch, "--dns-port=5356", f"--technitium-token-file={token_file}")
    assert run_kwargs["technitium_interval"] == 60.0
    client = run_kwargs["technitium_client"]
    assert isinstance(client, TechnitiumClient)
    assert client._token_file == str(token_file)
    assert (run_kwargs["dns_port"], run_kwargs["technitium_api_port"]) == (5356, 5380)
    assert _events(conn) == []
    with pytest.raises(TechnitiumError) as excinfo:
        client.get_settings()
    assert excinfo.value.status == MISSING_TOKEN


def test_main_reads_the_token_file_from_the_technitium_volume_by_default(conn, monkeypatch):
    client = _run_main(monkeypatch)["technitium_client"]
    assert client._token_file == "/auth/api-token"


def test_main_never_reads_a_token_from_its_environment(conn, monkeypatch, tmp_path):
    """internal #192: the token lives only in /auth/api-token; a token in the
    environment is ignored, so a missing file still fails closed."""
    monkeypatch.setenv("TECHNITIUM_API_TOKEN", "0123456789abcdef" * 4)
    client = _run_main(monkeypatch, f"--technitium-token-file={tmp_path / 'missing'}")["technitium_client"]
    with pytest.raises(TechnitiumError) as excinfo:
        client.get_settings()
    assert excinfo.value.status == MISSING_TOKEN


def test_a_cycle_without_a_token_file_sends_nothing(conn, monkeypatch, tmp_path):
    import technitium_client

    sent: list = []
    monkeypatch.setattr(technitium_client._OPENER, "open", lambda request, timeout=None: sent.append(request))
    client = TechnitiumClient("http://127.0.0.1:5380", str(tmp_path / "missing"))
    with pytest.raises(TechnitiumError, match="API token is missing or unreadable") as excinfo:
        _sync(conn, client).sync_once()
    assert excinfo.value.status == MISSING_TOKEN
    assert sent == []


def test_main_refuses_a_technitium_url_or_dns_port_it_cannot_enforce(capsys):
    with pytest.raises(SystemExit) as excinfo:
        controller_main.main(["--technitium-url=http://192.0.2.10:5380"])
    assert excinfo.value.code == 2
    assert "--technitium-url must be http://127.0.0.1:<port>" in capsys.readouterr().err
    with pytest.raises(SystemExit) as excinfo:
        controller_main.main(["--dns-port=70000"])
    assert excinfo.value.code == 2
    assert "--dns-port must be 1-65535" in capsys.readouterr().err


def test_main_with_no_technitium_sync_skips_the_loop(conn, monkeypatch):
    run_kwargs = _run_main(monkeypatch, "--no-technitium-sync")
    assert run_kwargs["technitium_interval"] is None and run_kwargs["technitium_client"] is None
    assert _events(conn) == []


def test_an_api_actually_bound_beyond_loopback_is_reported_even_when_its_setting_is_right(conn):
    """A web-service restart that finds its port busy falls back to another
    address without changing the setting; resending the setting would
    change nothing, so the event says to restart Technitium."""
    fake = _FakeTechnitium(_v15_settings())
    sync = _sync(conn, fake, listening=["0.0.0.0"])
    assert sync.sync_once() == []
    assert sync.sync_once() == []
    [(source, severity, message)] = _events(conn)
    assert (source, severity) == ("dns_server", "error")
    assert message.startswith("Technitium's API is listening on 0.0.0.0 although it is set to 127.0.0.1")


def test_a_failed_bind_event_write_does_not_stop_the_corrective_write(conn, monkeypatch):
    def locked(*args, **kwargs):
        raise technitium_sync.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(technitium_sync.system_events, "log_event", locked)
    fake = _FakeTechnitium(_v15_settings(webServiceLocalAddresses=["0.0.0.0"]))
    assert _sync(conn, fake).sync_once() == ["webServiceLocalAddresses"]


def test_tcp_listen_addresses_reads_ipv4_and_ipv6_listeners(tmp_path):
    header = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    tcp = tmp_path / "tcp"
    tcp.write_text(header
                   + "   0: 0100007F:1504 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 1\n"
                   + "   1: 00000000:1504 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 2\n"
                   + "   2: 0100007F:1504 0100007F:9C40 01 00000000:00000000 00:00000000 00000000     0        0 3\n"
                   + "   3: 00000000:14EC 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 4\n",
                   encoding="ascii")
    tcp6 = tmp_path / "tcp6"
    tcp6.write_text(header
                    + "   0: 00000000000000000000000000000000:1504 00000000000000000000000000000000:0000 0A 0 0 0 0 0 5\n",
                    encoding="ascii")
    assert technitium_sync.tcp_listen_addresses(5380, (str(tcp), str(tcp6))) == ["0.0.0.0", "127.0.0.1", "::"]
    assert technitium_sync.tcp_listen_addresses(5380, (str(tmp_path / "none"),)) is None


UNREACHABLE = "Technitium isn't answering its health check: the DNS server is stopped or failing"


class _Health:
    """Stands in for TechnitiumClient's health check alone."""

    def __init__(self, answering: bool = True) -> None:
        self.answering = answering

    def health_check(self) -> dict:
        if not self.answering:
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/dnsClient/healthCheck: refused")
        return {"server": "optigate-dns", "status": "ok"}


class _Clock:
    """DnsServerWatch's clock, moved by hand."""

    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now


def _write_status(directory, at: datetime, **over) -> None:
    fields = {
        "schema": 1, "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "started_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "plugin_version": "1.0.0", "policy_version": "a" * 64, "policy_generated_at": None, "policy_error": None,
        "counters": {}, "sets": [], "skipped_regex": [], "events_written": 0, "events_dropped": 0,
    }
    fields.update(over)
    (directory / "status.json").write_text(json.dumps(fields), encoding="utf-8")


def _write_policy(conn, directory, version: str, written: datetime) -> None:
    path = directory / "policy.json"
    path.write_text("{}", encoding="utf-8")
    os.utime(path, (written.timestamp(), written.timestamp()))
    db.set_setting(conn, "dns_policy_version", version)


def test_the_dns_server_watch_is_quiet_while_the_newest_policy_is_in_force(conn, tmp_path):
    clock = _Clock()
    _write_policy(conn, tmp_path, "a" * 64, clock.now - timedelta(minutes=10))
    _write_status(tmp_path, clock.now)
    assert DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True).check() is None
    assert _events(conn) == []


def test_a_down_technitium_is_one_event_and_one_recovery(conn, tmp_path):
    clock = _Clock()
    _write_policy(conn, tmp_path, "a" * 64, clock.now - timedelta(minutes=10))
    _write_status(tmp_path, clock.now)
    health = _Health(answering=False)
    watch = DnsServerWatch(conn, health, str(tmp_path), clock, port_answers=lambda: True)

    assert watch.check() == "unreachable"
    assert watch.check() == "unreachable"
    health.answering = True
    assert watch.check() is None

    assert _events(conn) == [
        ("dns_server", "error", UNREACHABLE),
        ("dns_server", "recovery", "The OptiGate DNS App is filtering with the newest DNS policy again"),
    ]


def test_a_plugin_that_stopped_reporting_is_named_with_its_last_report(conn, tmp_path):
    clock = _Clock()
    _write_policy(conn, tmp_path, "a" * 64, clock.now - timedelta(minutes=10))
    last = clock.now - timedelta(minutes=2)
    _write_status(tmp_path, last)

    DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True).check()

    assert _events(conn) == [("dns_server", "error", f"The OptiGate DNS App stopped reporting at "
                              f"{last:%Y-%m-%dT%H:%M:%SZ}: the plugin or Technitium has stopped")]


def test_a_refused_policy_is_reported_with_the_plugins_reason(conn, tmp_path):
    clock = _Clock()
    _write_policy(conn, tmp_path, "b" * 64, clock.now - timedelta(minutes=10))
    _write_status(tmp_path, clock.now, policy_error="rules[3]: match has two keys")

    DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True).check()

    assert _events(conn) == [("dns_server", "error", "The OptiGate DNS App refused the newest DNS policy and "
                              "still enforces the previous one: rules[3]: match has two keys")]


def test_a_new_policy_gets_a_minute_before_it_is_reported_as_not_applied(conn, tmp_path):
    clock = _Clock()
    watch = DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True)
    clock.now += timedelta(minutes=5)
    _write_policy(conn, tmp_path, "b" * 64, clock.now)
    _write_status(tmp_path, clock.now)  # the plugin still enforces "a" * 64
    assert watch.check() is None

    clock.now += timedelta(seconds=61)
    _write_status(tmp_path, clock.now)
    assert watch.check() == "policy_pending"
    assert _events(conn) == [("dns_server", "error", "The OptiGate DNS App hasn't applied the newest DNS policy "
                              "a minute after it was written; it still enforces aaaaaaaaaaaa")]


def test_policy_problems_wait_out_the_first_minute_after_a_controller_start(conn, tmp_path):
    clock = _Clock()
    _write_status(tmp_path, clock.now, policy_version=None, policy_error="policy.json not found")
    watch = DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True)
    assert watch.check() is None

    clock.now += timedelta(seconds=61)
    _write_status(tmp_path, clock.now, policy_version=None, policy_error="policy.json not found")
    assert watch.check() == "no_policy"
    assert _events(conn) == [("dns_server", "error", "The OptiGate DNS App has no DNS policy loaded, so devices "
                              "that ask it get SERVFAIL")]


def test_run_loop_records_a_down_technitium_before_the_settings_sync_fails(conn, tmp_path, wait_until):
    class _Down:
        def health_check(self):
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/dnsClient/healthCheck: refused")

        def get_settings(self):
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/settings/get: refused")

    errors: list[Exception] = []
    task = technitium_sync.run_loop(0.02, _Down(), 5356, 5380, on_error=errors.append, dns_dir=str(tmp_path))
    try:
        assert wait_until(lambda: errors)
    finally:
        task.stop()
    assert ("dns_server", "error", UNREACHABLE) in _events(conn)


def test_a_failing_watch_never_stops_the_settings_sync(conn, tmp_path, wait_until, monkeypatch):
    def broken(self):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(DnsServerWatch, "check", broken)
    fake = _FakeTechnitium(_v15_settings(logQueries=True))
    task = technitium_sync.run_loop(0.02, fake, 5356, 5380, dns_dir=str(tmp_path))
    try:
        assert wait_until(lambda: fake.sets)
    finally:
        task.stop()