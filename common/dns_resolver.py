#!/usr/bin/env python3
"""The upstream resolver choice for Technitium (docs/server/technitium.md):
forward lookups to DNS servers over one protocol (default Quad9 over
DNS-over-HTTPS) or resolve recursively, and whether answers are
DNSSEC-validated. controller/technitium_sync.py applies the stored choice
every cycle; whatever saves a new choice validates it by building a
ResolverSettings.

Accepted forwarders are a subset of Technitium's "name server address"
format, each in the form of its own protocol, so a saved value comes back
from Technitium's settings unchanged:

  Https       https://<host>[:<port>]/<path> (<IPv4>)
  Tls, Quic   tls://<host>:<port> (<IPv4>), quic://<host>:<port> (<IPv4>)
  Udp, Tcp    <IPv4>[:<port>]

The address in brackets spares Technitium a lookup of the server's own
name.

The backup resolvers are separate: Technitium itself has no backup-only
forwarder, so the OptiGate DNS App asks the backups' servers, all at once,
only when Technitium's own resolution failed. The controller copies the choice into
policy.json's "backup_resolver".

Stdlib only: common/ is also copied into the proxy image.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable

import db
import dns_layout
from dns_local_names import LocalName
from dns_settings_error import DnsSettingsError

UPSTREAM_MODE_SETTING = "dns_upstream_mode"
FORWARDERS_SETTING = "dns_forwarders"
FORWARDER_PROTOCOL_SETTING = "dns_forwarder_protocol"
DNSSEC_VALIDATION_SETTING = "dns_dnssec_validation"
BACKUP_SETTING = "dns_backup_resolver"

MODES = ("forward", "recursive")
PROTOCOLS = ("Https", "Tls", "Udp", "Tcp", "Quic")

DEFAULT_MODE = "forward"
DEFAULT_FORWARDERS = ("https://dns10.quad9.net/dns-query (9.9.9.10)",)
DEFAULT_PROTOCOL = "Https"
DEFAULT_DNSSEC_VALIDATION = True
DEFAULT_BACKUP = ("cloudflare", "google")
# "No backup" in the setting's first, single-value form (internal #397).
_SINGLE_BACKUP_OFF = "off"

# A DNS name of two or more labels; an IPv4 address and a port, both
# range-checked after matching.
_HOST = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+"
_IPV4 = r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}"
_PORT = r"[0-9]{1,5}"

_HTTPS_FORM = re.compile(
    rf"https://(?P<host>{_HOST})(?::(?P<port>{_PORT}))?(?P<path>/[A-Za-z0-9._~/-]*) \((?P<ip>{_IPV4})\)"
)
_TLS_QUIC_FORM = re.compile(rf"(?P<scheme>tls|quic)://(?P<host>{_HOST}):(?P<port>{_PORT}) \((?P<ip>{_IPV4})\)")
_PLAIN_FORM = re.compile(rf"(?P<ip>{_IPV4})(?::(?P<port>{_PORT}))?")


class ResolverSettingsError(DnsSettingsError):
    """An invalid resolver choice."""


class ResolverSettings:
    """The resolver choice, always valid: forwarding has at least one
    forwarder, and every forwarder has its protocol's form. Forwarders are
    kept canonical: host in lower case, no leading zeros in ports, no
    plain :53."""

    _MAX_FORWARDER_LENGTH = 300

    def __init__(self, mode: str, forwarders: Iterable[str], protocol: str, dnssec_validation: bool) -> None:
        if mode not in MODES:
            raise ResolverSettingsError(
                "settings.resolver.unknown_mode", "Choose forwarding or recursive resolution.",
                field=UPSTREAM_MODE_SETTING,
            )
        if protocol not in PROTOCOLS:
            raise ResolverSettingsError(
                "settings.resolver.bad_protocol",
                "Choose DNS-over-HTTPS, DNS-over-TLS, DNS-over-QUIC, UDP or TCP.",
                field=FORWARDER_PROTOCOL_SETTING,
            )
        canonical = tuple(self._canonical_forwarder(value, protocol) for value in forwarders)
        if mode == "forward" and not canonical:
            raise ResolverSettingsError(
                "settings.resolver.no_forwarder", "Add at least one DNS server to forward to.",
                field=FORWARDERS_SETTING,
            )

        self._mode = mode
        self._forwarders = canonical
        self._protocol = protocol
        self._dnssec_validation = bool(dnssec_validation)

    @classmethod
    def defaults(cls) -> ResolverSettings:
        return cls(DEFAULT_MODE, DEFAULT_FORWARDERS, DEFAULT_PROTOCOL, DEFAULT_DNSSEC_VALIDATION)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> ResolverSettings:
        """The stored choice. A missing or invalid value falls back to its
        default; forwarders that don't fit the stored protocol fall back
        together with it, to Quad9 over DNS-over-HTTPS."""
        mode = db.get_setting(conn, UPSTREAM_MODE_SETTING)
        if mode not in MODES:
            mode = DEFAULT_MODE

        protocol = db.get_setting(conn, FORWARDER_PROTOCOL_SETTING)
        if protocol not in PROTOCOLS:
            protocol = DEFAULT_PROTOCOL

        stored_dnssec = db.get_setting(conn, DNSSEC_VALIDATION_SETTING)
        dnssec_validation = stored_dnssec == "1" if stored_dnssec in ("0", "1") else DEFAULT_DNSSEC_VALIDATION

        forwarders = cls._stored_forwarders(db.get_setting(conn, FORWARDERS_SETTING))
        try:
            return cls(mode, forwarders, protocol, dnssec_validation)
        except ResolverSettingsError:
            return cls(mode, DEFAULT_FORWARDERS, DEFAULT_PROTOCOL, dnssec_validation)

    def save(self, conn: sqlite3.Connection) -> None:
        """Writes the four settings rows; the caller commits."""
        db.set_setting(conn, UPSTREAM_MODE_SETTING, self._mode)
        db.set_setting(conn, FORWARDERS_SETTING, json.dumps(list(self._forwarders)))
        db.set_setting(conn, FORWARDER_PROTOCOL_SETTING, self._protocol)
        db.set_setting(conn, DNSSEC_VALIDATION_SETTING, "1" if self._dnssec_validation else "0")

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def forwarders(self) -> tuple[str, ...]:
        return self._forwarders

    @property
    def protocol(self) -> str:
        return self._protocol

    @property
    def dnssec_validation(self) -> bool:
        return self._dnssec_validation

    def technitium_params(self) -> dict[str, str]:
        """Technitium settings/set parameters. Technitium reads
        forwarderProtocol only together with forwarders (and assumes Udp
        without it), so the two always travel together; "false" clears the
        forwarders, which makes Technitium resolve recursively."""
        if self._mode == "recursive":
            params = {"forwarders": "false"}
        else:
            params = {"forwarders": ",".join(self._forwarders), "forwarderProtocol": self._protocol}
        params["dnssecValidation"] = "true" if self._dnssec_validation else "false"
        return params

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ResolverSettings):
            return NotImplemented
        return self._key() == other._key()

    def __repr__(self) -> str:
        return (f"ResolverSettings({self._mode!r}, {self._forwarders!r}, "
                f"{self._protocol!r}, {self._dnssec_validation!r})")

    def _key(self) -> tuple:
        return self._mode, self._forwarders, self._protocol, self._dnssec_validation

    @staticmethod
    def _stored_forwarders(raw: str | None) -> tuple[str, ...]:
        """dns_forwarders' JSON list; the default list when it is missing or not a list of strings."""
        try:
            value = json.loads(raw) if raw is not None else None
        except ValueError:
            value = None
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return tuple(value)
        return DEFAULT_FORWARDERS

    @classmethod
    def _canonical_forwarder(cls, value: object, protocol: str) -> str:
        text = value.strip() if isinstance(value, str) else ""
        canonical = cls._match_forwarder(text, protocol) if len(text) <= cls._MAX_FORWARDER_LENGTH else None
        if canonical is None:
            shown = text if isinstance(value, str) else repr(value)
            raise ResolverSettingsError(
                "settings.resolver.bad_forwarder",
                f"{shown} isn't a DNS server address OptiGate accepts for this protocol.",
                params={"value": shown}, field=FORWARDERS_SETTING,
            )
        return canonical

    @classmethod
    def _match_forwarder(cls, text: str, protocol: str) -> str | None:
        """`text` in its canonical form for `protocol`, or None when it isn't an accepted form."""
        if protocol == "Https":
            match = _HTTPS_FORM.fullmatch(text)
            refused = (dns_layout.PLAIN_DNS_PORT, dns_layout.DNS_OVER_TLS_PORT)
            if match and LocalName.is_address(match["ip"]) and cls._port_ok(match["port"], refused):
                port = f":{int(match['port'])}" if match["port"] else ""
                return f"https://{match['host'].lower()}{port}{match['path']} ({match['ip']})"
            return None

        if protocol in ("Tls", "Quic"):
            match = _TLS_QUIC_FORM.fullmatch(text)
            if (match and match["scheme"] == protocol.lower() and LocalName.is_address(match["ip"])
                    and cls._port_ok(match["port"], (dns_layout.PLAIN_DNS_PORT,))):
                return f"{match['scheme']}://{match['host'].lower()}:{int(match['port'])} ({match['ip']})"
            return None

        match = _PLAIN_FORM.fullmatch(text)
        if match and LocalName.is_address(match["ip"]) and cls._port_ok(match["port"], (dns_layout.DNS_OVER_TLS_PORT,)):
            port = int(match["port"]) if match["port"] else dns_layout.PLAIN_DNS_PORT
            return match["ip"] if port == dns_layout.PLAIN_DNS_PORT else f"{match['ip']}:{port}"
        return None

    @staticmethod
    def _port_ok(text: str | None, refused: tuple[int, ...]) -> bool:
        return text is None or (dns_layout.is_port(int(text)) and int(text) not in refused)


class ResolverPreset:
    """A public resolver the Settings card offers by name: its DNS-over-HTTPS endpoint once per published
    IPv4 address, in Technitium's form, so Technitium connects to the address without looking the name up.
    Built through ResolverSettings, so a preset that isn't an accepted forwarding choice fails at import."""

    def __init__(self, preset_id: str, forwarders: Iterable[str], protocol: str) -> None:
        settings = ResolverSettings("forward", forwarders, protocol, DEFAULT_DNSSEC_VALIDATION)

        self._id = preset_id
        self._forwarders = settings.forwarders
        self._protocol = settings.protocol

    @property
    def id(self) -> str:
        return self._id

    @property
    def forwarders(self) -> tuple[str, ...]:
        return self._forwarders

    @property
    def protocol(self) -> str:
        return self._protocol

    def matches(self, settings: ResolverSettings) -> bool:
        """Whether every forwarder `settings` holds is one of this preset's, over its protocol. The default
        single Quad9 forwarder counts as the Quad9 preset."""
        return (bool(settings.forwarders) and settings.protocol == self._protocol
                and set(settings.forwarders) <= set(self._forwarders))

    def to_json(self) -> dict:
        return {"id": self._id, "forwarders": list(self._forwarders), "protocol": self._protocol}


# The providers' published DNS-over-HTTPS endpoints and IPv4 addresses. Quad9's dns10 is its unfiltered
# service, OptiGate's default upstream (DEFAULT_FORWARDERS): OptiGate does the filtering itself.
PRESETS = (
    ResolverPreset("quad9", ("https://dns10.quad9.net/dns-query (9.9.9.10)",
                             "https://dns10.quad9.net/dns-query (149.112.112.10)"), "Https"),
    ResolverPreset("cloudflare", ("https://cloudflare-dns.com/dns-query (1.1.1.1)",
                                  "https://cloudflare-dns.com/dns-query (1.0.0.1)"), "Https"),
    ResolverPreset("google", ("https://dns.google/dns-query (8.8.8.8)",
                              "https://dns.google/dns-query (8.8.4.4)"), "Https"),
)


class BackupResolver:
    """The backup resolvers: any of PRESETS, all asked at once by the OptiGate DNS App only when
    Technitium's own resolution failed; none turns the backup off. Always valid: known presets, each
    once, in PRESETS' order."""

    def __init__(self, choices: Iterable[str]) -> None:
        wanted = set(choices)
        known = {preset.id for preset in PRESETS}
        if not wanted <= known:
            raise ResolverSettingsError(
                "settings.resolver.bad_backup", "Choose backup DNS servers from the list, or none.",
                field=BACKUP_SETTING,
            )
        chosen = tuple(preset for preset in PRESETS if preset.id in wanted)

        self._choices = tuple(preset.id for preset in chosen)
        self._servers = tuple(server for preset in chosen for server in preset.forwarders)

    @classmethod
    def defaults(cls) -> BackupResolver:
        return cls(DEFAULT_BACKUP)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> BackupResolver:
        """The stored choice (a JSON list of preset ids); a missing or damaged one is the default, so a
        damaged row never turns the backup off. A row in the first, single-value form ("off" or one
        preset id) keeps its meaning."""
        raw = db.get_setting(conn, BACKUP_SETTING)
        if raw == _SINGLE_BACKUP_OFF:
            return cls(())
        if raw is not None and any(preset.id == raw for preset in PRESETS):
            return cls((raw,))
        try:
            value = json.loads(raw) if raw is not None else None
        except ValueError:
            value = None
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            return cls.defaults()
        try:
            return cls(value)
        except ResolverSettingsError:
            return cls.defaults()

    def save(self, conn: sqlite3.Connection) -> None:
        """Writes the settings row; the caller commits."""
        db.set_setting(conn, BACKUP_SETTING, json.dumps(list(self._choices)))

    @property
    def choices(self) -> tuple[str, ...]:
        return self._choices

    @property
    def servers(self) -> tuple[str, ...]:
        """policy.json's "backup_resolver": the chosen presets' DNS-over-HTTPS servers; none when off."""
        return self._servers

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BackupResolver):
            return NotImplemented
        return self._choices == other._choices

    def __repr__(self) -> str:
        return f"BackupResolver({self._choices!r})"
