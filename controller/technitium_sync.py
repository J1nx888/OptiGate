#!/usr/bin/env python3
"""Keeps Technitium DNS Server's settings equal to what OptiGate enforces
(docs/server/technitium.md): its DNS listeners, its API on 127.0.0.1 only,
no built-in blocking, no optional protocols, the cache and logging
choices, and the upstream resolver (common/dns_resolver.py).

Every cycle reads /api/settings/get, sends only the keys that differ, and
sends the web-service keys in a last call of their own: changing them
restarts Technitium's web service two seconds after it answers. A change
made in Technitium's console is reverted within one cycle. An API set,
or actually listening, anywhere but 127.0.0.1 is also recorded on the
Events page (source dns_server), once per distinct finding. The actual
listener comes from /proc/net/tcp*: the controller shares the host's
network namespace, and a web-service restart that finds its port busy
falls back to another address without changing the setting.

Before the settings, every cycle checks the DNS server itself
(DnsServerWatch, common/dns_status.py): Technitium answering, the
OptiGate DNS App's status.json fresh, and the newest policy in force. A
problem is recorded under the same source when it appears, changes or
clears. A problem in three checks in a row raises the Technitium-trouble
alert (TroubleAlert, common/technitium_alert.py).
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Callable

import db
import dns_layout
import dns_status
import system_events
from dns_resolver import ResolverSettings
from periodic import PeriodicTask
from technitium_alert import ALERT_SETTING, EVENT_SOURCE, LOOKUP_CHECK_NAME, Alert, DnsProbe
from technitium_client import TechnitiumClient, TechnitiumError

log = logging.getLogger("controller.technitium_sync")

API_BIND_ADDRESS = "127.0.0.1"
BIND_EVENT_SOURCE = "dns_server"

# Where the kernel lists TCP sockets for this network namespace.
PROC_NET_TCP = ("/proc/net/tcp", "/proc/net/tcp6")
_TCP_LISTEN = "0A"

# Changing these restarts Technitium's web service, so they go last.
WEB_SERVICE_KEYS = ("webServiceLocalAddresses", "webServiceHttpPort", "webServiceEnableTls")

# Settings OptiGate keeps fixed, whatever is changed in Technitium's console.
FIXED_SETTINGS: dict[str, str] = {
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
    # No query-rate limits. Technitium's defaults (600 queries a minute per
    # address, 6,000 per /24, averaged over 5 minutes) would drop a busy
    # household's lookups; the previous DNS server allowed 1000 queries a second per client.
    "qpmPrefixLimitsIPv4": "false",
    "qpmPrefixLimitsIPv6": "false",
}


def tcp_listen_addresses(port: int, paths: tuple[str, ...] = PROC_NET_TCP) -> list[str] | None:
    """The local addresses with a TCP socket listening on `port`, sorted;
    None when none of `paths` can be read (not Linux)."""
    found: set[str] = set()
    readable = False
    for path in paths:
        try:
            with open(path, encoding="ascii") as f:
                lines = f.read().splitlines()[1:]
        except OSError:
            continue
        readable = True
        for line in lines:
            fields = line.split()
            if len(fields) < 4 or fields[3] != _TCP_LISTEN or ":" not in fields[1]:
                continue
            address, port_hex = fields[1].rsplit(":", 1)
            try:
                if int(port_hex, 16) == port:
                    found.add(_proc_address(address))
            except ValueError:
                continue
    return sorted(found) if readable else None


def _proc_address(hex_address: str) -> str:
    """An address as /proc/net/tcp* prints it: 32-bit words in host
    (little-endian) byte order, one word for IPv4, four for IPv6."""
    if len(hex_address) not in (8, 32):
        raise ValueError(hex_address)
    raw = b"".join(bytes.fromhex(hex_address[i:i + 8])[::-1] for i in range(0, len(hex_address), 8))
    return str(ipaddress.ip_address(raw))


@dataclass(frozen=True)
class TechnitiumPorts:
    """Technitium's DNS listener port and its API port."""

    dns: int
    api: int

    def __post_init__(self) -> None:
        for name, port in (("dns_port", self.dns), ("api_port", self.api)):
            if not dns_layout.is_port(port):
                raise ValueError(f"{name} must be 1-65535, got {port}")


class DesiredTechnitiumSettings:
    """The settings/set parameters OptiGate wants: the fixed settings, the
    DNS listener, the API's address and port, and the resolver choice."""

    def __init__(self, resolver: ResolverSettings, ports: TechnitiumPorts) -> None:
        self._resolver = resolver
        self._ports = ports

    def dns_endpoints(self) -> tuple[str, ...]:
        """Where Technitium answers DNS: every IPv4 address on the DNS port,
        and the box-only listener Squid and destination_check ask."""
        return (f"0.0.0.0:{self._ports.dns}", "%s:%d" % dns_layout.BOX_RESOLVER)

    def params(self) -> dict[str, str]:
        params = dict(FIXED_SETTINGS)
        params["dnsServerLocalEndPoints"] = ",".join(self.dns_endpoints())
        params["webServiceLocalAddresses"] = API_BIND_ADDRESS
        params["webServiceHttpPort"] = str(self._ports.api)
        params.update(self._resolver.technitium_params())
        return params


class SettingsDiff:
    """Which desired settings differ from what settings/get reported.
    Values compare in settings/set's text form: booleans "true"/"false",
    numbers as digits, lists comma-joined (listener lists in any order),
    and null or an empty list as "false"."""

    _LIST_KEYS = frozenset({"dnsServerLocalEndPoints", "webServiceLocalAddresses", "forwarders", "blockListUrls"})
    _UNORDERED_LIST_KEYS = frozenset({"dnsServerLocalEndPoints", "webServiceLocalAddresses"})
    _PAIRED_KEYS = frozenset({"forwarders", "forwarderProtocol"})

    def __init__(self, desired: dict[str, str], actual: dict) -> None:
        missing = sorted(key for key in desired if key not in actual)
        if missing:
            raise TechnitiumError("Technitium's settings have no " + ", ".join(missing))
        self._desired = dict(desired)
        self._actual = actual

    def changed_keys(self) -> list[str]:
        """The desired keys to send, in desired order. forwarders and
        forwarderProtocol go together: Technitium reads the protocol only
        alongside the forwarders."""
        changed = {
            key for key in self._desired
            if self._text(key, self._actual[key]) != self._text(key, self._desired[key])
        }
        if changed & self._PAIRED_KEYS:
            changed |= self._PAIRED_KEYS & set(self._desired)
        return [key for key in self._desired if key in changed]

    @classmethod
    def _text(cls, key: str, value: object) -> str:
        if value is None or value == []:
            return "false"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, list):
            items = [str(item) for item in value]
        elif key in cls._LIST_KEYS and value != "false":
            items = str(value).split(",")
        else:
            return str(value)
        if key in cls._UNORDERED_LIST_KEYS:
            items = sorted(items)
        return ",".join(items)


class ApiBindWatch:
    """Records a dns_server event when Technitium's API is set, or actually
    listening, anywhere but 127.0.0.1: once when the finding appears or
    changes, and a recovery once it is gone (as sni_router_sync records
    relay problems)."""

    def __init__(self, conn: sqlite3.Connection,
                 listen_addresses: Callable[[int], list[str] | None] = tcp_listen_addresses) -> None:
        self._conn = conn
        self._listen_addresses = listen_addresses
        self._last_problem: str | None = None

    def check(self, addresses: object, api_port: int) -> None:
        """record() with what is actually bound on `api_port`."""
        self.record(addresses, self._listen_addresses(api_port))

    def record(self, addresses: object, listening: list[str] | None = None) -> None:
        """`addresses` is the webServiceLocalAddresses setting; `listening`
        the addresses actually bound on the API port (None: unknown)."""
        problem = self._problem(addresses, listening)
        if problem == self._last_problem:
            return
        if problem is None:
            system_events.log_event(
                self._conn, BIND_EVENT_SOURCE, "recovery", f"Technitium's API listens on {API_BIND_ADDRESS} only again"
            )
        else:
            system_events.log_event(self._conn, BIND_EVENT_SOURCE, "error", problem)
        self._last_problem = problem

    @staticmethod
    def _problem(addresses: object, listening: list[str] | None) -> str | None:
        if addresses != [API_BIND_ADDRESS]:
            shown = ", ".join(str(item) for item in addresses) if isinstance(addresses, list) else str(addresses)
            return f"Technitium's API was listening on {shown}; set back to {API_BIND_ADDRESS}"
        wider = [address for address in listening or () if address != API_BIND_ADDRESS]
        if wider:
            # The setting is right, so resending it changes nothing: only a
            # restart binds the configured address again.
            return (f"Technitium's API is listening on {', '.join(wider)} although it is set to "
                    f"{API_BIND_ADDRESS}; restart technitium once its port is free")
        return None


class TroubleAlert:
    """The Technitium-trouble alert: a DNS server problem in CHECKS checks
    in a row raises it -- an `error` event naming the problem, and the
    `dns_server_alert` setting Health shows -- once per episode. dns_status's
    checks don't use the DNS port (its API health check only resolves
    `localhost`), so the port devices use is asked too: a dead listener or
    an upstream that fails every lookup is a problem as well. CHECKS good
    checks in a row clear it with a `recovery` event. A stored alert that
    can't be read changes nothing."""

    CHECKS = 3
    PORT_SILENT = "dns_port_silent"
    PORT_SILENT_MESSAGE = "its DNS port gets no usable answer to a lookup of " + LOOKUP_CHECK_NAME

    def __init__(self, conn: sqlite3.Connection, port_answers: Callable[[], bool]) -> None:
        self._conn = conn
        self._port_answers = port_answers
        self._bad = 0
        self._good = 0

    def observe(self, problem: str | None, message: str | None) -> None:
        try:
            active = Alert.stored(self._conn) is not None
        except sqlite3.Error:
            log.warning("reading %s failed; the Technitium-trouble alert keeps its state", ALERT_SETTING)
            return
        if problem is None and not self._port_answers():
            problem, message = self.PORT_SILENT, self.PORT_SILENT_MESSAGE
        if problem is None:
            self._good, self._bad = self._good + 1, 0
        else:
            self._bad, self._good = self._bad + 1, 0
        if not active and self._bad >= self.CHECKS:
            self._raise(problem, message)
        elif active and self._good >= self.CHECKS:
            self._clear("Technitium is working properly again; the Technitium-trouble alert is cleared")

    def _raise(self, problem: str, message: str) -> None:
        text = f"Technitium isn't working properly: {message}."
        with db.transaction(self._conn):
            db.set_setting(self._conn, ALERT_SETTING, json.dumps(
                Alert(problem, text, db.now_iso()).to_json(), sort_keys=True))
            system_events.log_event(self._conn, EVENT_SOURCE, "error", text)

    def _clear(self, text: str) -> None:
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM settings WHERE key = ?", (ALERT_SETTING,))
            system_events.log_event(self._conn, EVENT_SOURCE, "recovery", text)


class DnsServerWatch:
    """Records a dns_server event when the DNS server stops filtering the
    way the controller intends (common/dns_status.py): once when a problem
    appears or changes, and a recovery once it clears, as ApiBindWatch
    does. Policy problems wait out POLICY_GRACE_SECONDS after the
    controller starts, while its policy loop writes the first file."""

    RECOVERED = "The OptiGate DNS App is filtering with the newest DNS policy again"

    def __init__(
        self,
        conn: sqlite3.Connection,
        client: TechnitiumClient,
        directory: str,
        clock: Callable[[], datetime] = partial(datetime.now, timezone.utc),
        *,
        port_answers: Callable[[], bool],
    ) -> None:
        if not directory:
            raise ValueError("DnsServerWatch needs the DNS directory")
        self._conn = conn
        self._client = client
        self._directory = directory
        self._clock = clock
        self._started = clock()
        self._last_message: str | None = None
        self._alert = TroubleAlert(conn, port_answers)

    def check(self) -> str | None:
        """Looks once, records any change, and returns the problem found
        (a dns_status code), or None."""
        now = self._clock()
        check = dns_status.DnsServerCheck.load(self._conn, self._directory, dns_status.answers(self._client), now)
        problem = check.problem()
        # A policy problem inside the start-up grace counts neither way for
        # the alert: a controller restart must neither raise it early nor
        # clear one while Technitium still refuses its policy.
        in_grace = problem in dns_status.POLICY_PROBLEMS and self._starting(now)
        if in_grace:
            problem = None

        message = None if problem is None else self._message(problem, check)
        if message != self._last_message:
            if message is None:
                system_events.log_event(self._conn, BIND_EVENT_SOURCE, "recovery", self.RECOVERED)
            else:
                system_events.log_event(self._conn, BIND_EVENT_SOURCE, "error", message)
            self._last_message = message
        if not in_grace:
            self._alert.observe(problem, message)
        return problem

    def _starting(self, now: datetime) -> bool:
        return now - self._started < timedelta(seconds=dns_status.POLICY_GRACE_SECONDS)

    def _message(self, problem: str, check: dns_status.DnsServerCheck) -> str:
        status = check.status
        if problem == dns_status.UNREACHABLE:
            return "Technitium isn't answering its health check: the DNS server is stopped or failing"
        if problem == dns_status.STATUS_MISSING:
            path = os.path.join(self._directory, dns_layout.STATUS_FILE)
            return f"The OptiGate DNS App has never written {path}: the plugin isn't running in Technitium"
        if problem == dns_status.STATUS_STALE:
            at = status.at.strftime(dns_status.TIME_FORMAT)
            return f"The OptiGate DNS App stopped reporting at {at}: the plugin or Technitium has stopped"
        if problem == dns_status.POLICY_ERROR:
            return ("The OptiGate DNS App refused the newest DNS policy and still enforces the previous one: "
                    f"{status.policy_error}")
        if problem == dns_status.NO_POLICY:
            return "The OptiGate DNS App has no DNS policy loaded, so devices that ask it get SERVFAIL"
        return ("The OptiGate DNS App hasn't applied the newest DNS policy a minute after it was written; "
                f"it still enforces {status.policy_version[:dns_layout.POLICY_VERSION_SHOWN]}")


class TechnitiumSettingsSync:
    """One reconcile of Technitium's settings per sync_once() call."""

    def __init__(self, conn: sqlite3.Connection, client: TechnitiumClient, bind_watch: ApiBindWatch,
                 ports: TechnitiumPorts) -> None:
        self._conn = conn
        self._client = client
        self._bind_watch = bind_watch
        self._ports = ports

    def sync_once(self) -> list[str]:
        """Sends what differs; returns the keys sent, in the order sent."""
        desired = DesiredTechnitiumSettings(ResolverSettings.load(self._conn), self._ports).params()
        actual = self._client.get_settings()
        diff = SettingsDiff(desired, actual)
        try:
            self._bind_watch.check(actual["webServiceLocalAddresses"], self._ports.api)
        except Exception:  # noqa: BLE001 -- recording must never stop the corrective write below
            log.exception("recording Technitium's API bind check failed")

        changed = diff.changed_keys()
        general = {key: desired[key] for key in changed if key not in WEB_SERVICE_KEYS}
        web = {key: desired[key] for key in changed if key in WEB_SERVICE_KEYS}
        if general:
            self._client.set_settings(general)
        if web:
            self._client.set_settings(web)

        sent = list(general) + list(web)
        if sent:
            log.info("technitium settings set: %s", ", ".join(sent))
        return sent


def run_loop(
    interval: float,
    client: TechnitiumClient,
    dns_port: int,
    api_port: int,
    on_error: Callable[[Exception], None] | None = None,
    on_success: Callable[[], None] | None = None,
    dns_dir: str = dns_layout.DEFAULT_DIR,
) -> PeriodicTask:
    """Runs DnsServerWatch.check() and then TechnitiumSettingsSync.sync_once()
    every `interval` seconds on its own thread. The watch goes first, so a
    Technitium that is down is recorded although the settings sync then fails."""
    def build(conn: sqlite3.Connection) -> tuple[DnsServerWatch, TechnitiumSettingsSync]:
        return (
            DnsServerWatch(conn, client, dns_dir, port_answers=partial(DnsProbe().port_answers, dns_port)),
            TechnitiumSettingsSync(conn, client, ApiBindWatch(conn), TechnitiumPorts(dns_port, api_port)),
        )

    def step(parts: tuple[DnsServerWatch, TechnitiumSettingsSync]) -> None:
        watch, sync = parts
        try:
            watch.check()
        except Exception:  # never let the watch cost a settings cycle
            log.exception("DNS server check failed")
        sync.sync_once()

    return PeriodicTask.with_built(
        interval, build, step, thread_name="technitium-sync", on_error=on_error, on_success=on_success
    )
