"""Rules -> Filters -> Check a name, and the Report's "Why?": what the OptiGate DNS App decides for a name asked
by a device, an address or an unknown device, and why. The App answers its explain query (a TXT query under
dns_layout.EXPLAIN_ZONE) only for the box; the dashboard is host-networked, so its query to 127.0.0.1 is the box's.
The answer names policy rules, categories and filter lists by number; this module names them after the household's
rows, says which OptiGate feature wrote each rule, and reads the list lines each filter-list rule came from in the
text the controller keeps next to the list's files (common/filter_lists.py, ListSource)."""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import sqlite3
import struct
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import unquote_to_bytes, urlsplit

import dns_layout
import dns_report_sync
import hashed_set
import plain_number
import tunnel
from dns_wire import RCODE_NOERROR, TYPE_TXT, WireQuestion
from filter_lists import FilterListFiles, RuleLine, SourceLines
from services.result import ServiceError, not_found

# Where the optigate_dns volume is mounted; tests point it at a temp folder.
DNS_DIR = dns_layout.DEFAULT_DIR

UNKNOWN_CLIENT = "unknown"

# The longest name an explain query has room for whatever the client and query type: the whole query name holds
# dns_layout.MAX_NAME_LENGTH characters, and the zone, the client and the type take up to 59 of them.
MAX_NAME_LENGTH = 190

# The query types the tool offers (filter-list rules can be for MX or TXT lookups); the explain query spells them in
# lower case.
QTYPES = ("A", "AAAA", "HTTPS", "MX", "TXT")
DEFAULT_QTYPE = "A"

# Technitium answers on loopback in milliseconds; a hung server must not hold the request.
QUERY_TIMEOUT = 3.0

# The DNS App's answer format this module reads, and the prefix of a string that goes on with the one before.
ANSWER_FORMAT = "1"
CONTINUATION = "+"

_LOOPBACK = "127.0.0.1"
# A DNS message over TCP starts with its length (RFC 1035 4.2.2).
_TCP_LENGTH = struct.Struct("!H")
_LABEL = re.compile(r"[a-z0-9_-]{1,63}")
_BAD_CLIENT = "Choose a device, type an IPv4 address, or check an unknown device."


@dataclass(frozen=True)
class ExplainRequest:
    """What to check: a name (lower case, no trailing dot, an international name's labels as punycode), a query type,
    and either a device (checked at the address it holds now) or a client: an IPv4 address or UNKNOWN_CLIENT."""

    name: str
    qtype: str
    device_id: int | None = None
    client: str | None = None

    @classmethod
    def from_args(cls, args: Mapping[str, str]) -> ExplainRequest:
        """The query string's name, qtype (A when absent), and device or client; ServiceError (400) naming the field
        at fault."""
        name = cls.name_of(args.get("name") or "")
        qtype = (args.get("qtype") or DEFAULT_QTYPE).strip().upper()
        if qtype not in QTYPES:
            raise ServiceError("dns.explain.bad_qtype", "Choose A, AAAA, HTTPS, MX or TXT.", field="qtype")

        device = (args.get("device") or "").strip()
        client = (args.get("client") or "").strip().lower()
        device_id = plain_number.parse(device)
        if bool(device) == bool(client) or (device and device_id is None):
            raise ServiceError("dns.explain.bad_client", _BAD_CLIENT, field="client")
        if device:
            return cls(name, qtype, device_id=device_id)
        if client != UNKNOWN_CLIENT and not cls.is_ipv4(client):
            raise ServiceError("dns.explain.bad_client", _BAD_CLIENT, field="client")
        return cls(name, qtype, client=client)

    @staticmethod
    def name_of(raw: str) -> str:
        """A typed name, or a pasted address's host, as a device looks it up; ServiceError (400) when it can't be."""
        text = raw.strip()
        if "://" in text:
            try:
                text = urlsplit(text).hostname or ""
            except ValueError:
                raise ServiceError("dns.explain.bad_name", "That isn't a name a device can look up.",
                                   field="name") from None
        text = text.strip().rstrip(".").lower()
        if not text:
            raise ServiceError("dns.explain.name_required", "Type a name to check.", field="name")

        try:
            name = text.encode("idna").decode("ascii")
        except UnicodeError:
            name = ""
        if not name or not all(_LABEL.fullmatch(label) for label in name.split(".")):
            raise ServiceError("dns.explain.bad_name", "That isn't a name a device can look up.", field="name")
        if len(name) > MAX_NAME_LENGTH:
            raise ServiceError(
                "dns.explain.name_too_long", f"Names up to {MAX_NAME_LENGTH} characters can be checked.",
                params={"max": MAX_NAME_LENGTH}, field="name",
            )
        return name

    @staticmethod
    def is_ipv4(text: str) -> bool:
        try:
            return str(ipaddress.IPv4Address(text)) == text
        except ValueError:
            return False


@dataclass(frozen=True)
class ExplainClient:
    """Who the name is checked for: an IPv4 address (None for an unknown device) and the device holding it now."""

    address: str | None
    device_id: int | None = None
    device_name: str | None = None

    @classmethod
    def of(cls, conn: sqlite3.Connection, request: ExplainRequest) -> ExplainClient:
        """A device at its address now (404 when it is gone, 409 when it has none), an address with the device that
        holds it now if one does, or an unknown device."""
        if request.device_id is not None:
            return cls._device(conn, request.device_id)
        if request.client == UNKNOWN_CLIENT:
            return cls(None)

        device = conn.execute(
            "SELECT d.id, d.label, d.mac_address FROM device_bindings b JOIN devices d ON d.id = b.device_id "
            "WHERE b.ipv4_address = ? AND b.active = 1 ORDER BY b.last_seen_at DESC LIMIT 1",
            (request.client,),
        ).fetchone()
        if device is None:
            return cls(request.client)
        return cls(request.client, device["id"], device["label"] or device["mac_address"])

    @classmethod
    def _device(cls, conn: sqlite3.Connection, device_id: int) -> ExplainClient:
        device = conn.execute("SELECT id, label, mac_address FROM devices WHERE id = ?", (device_id,)).fetchone()
        if device is None:
            raise not_found("devices.not_found", "That device no longer exists.")

        name = device["label"] or device["mac_address"]
        address = cls.address_of(conn, device_id)
        if address is None:
            raise ServiceError(
                "dns.explain.device_offline",
                f"{name} has no address right now. Check it as an unknown device instead.",
                params={"name": name}, status=409, field="device",
            )
        return cls(address, device_id, name)

    @staticmethod
    def address_of(conn: sqlite3.Connection, device_id: int) -> str | None:
        """The IPv4 address a device holds now, or None: its address at home,
        else a protected phone's address in the tunnel. Both get the
        device's own rules (controller/dns_rules.EligibleDevices, which also
        counts an address in the tunnel range as the peer's only)."""
        binding = conn.execute(
            "SELECT ipv4_address FROM device_bindings WHERE device_id = ? AND active = 1 "
            "ORDER BY last_seen_at DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        if binding is not None and not tunnel.in_range(conn, binding["ipv4_address"]):
            return binding["ipv4_address"]
        return tunnel.address_for_device(conn, device_id)

    @property
    def label(self) -> str:
        """The client as the explain query spells it."""
        return self.address.replace(".", "-") if self.address else UNKNOWN_CLIENT

    def to_json(self) -> dict:
        return {
            "ip": self.address,
            "unknown": self.address is None,
            "device_id": self.device_id,
            "device_name": self.device_name,
        }


class ExplainLookup:
    """Asks Technitium's DNS listener on 127.0.0.1 one explain query, over TCP, so an answer of any size arrives
    whole."""

    def __init__(self, port: int, timeout: float = QUERY_TIMEOUT) -> None:
        if not dns_layout.is_port(port):
            raise ValueError(f"not a port: {port}")
        self._port = port
        self._timeout = timeout

    @classmethod
    def from_env(cls, timeout: float = QUERY_TIMEOUT) -> ExplainLookup:
        """Technitium's DNS_PORT, as docker-compose.yml passes it, or its default."""
        port = plain_number.parse(os.environ.get("DNS_PORT", ""))
        if port is None or not dns_layout.is_port(port):
            port = dns_layout.DEFAULT_TECHNITIUM_DNS_PORT
        return cls(port, timeout)

    def ask(self, request: ExplainRequest, client: ExplainClient) -> list[bytes] | None:
        """The character-strings of the one TXT record that answers the explain query; None when the answer holds
        no such record (the App didn't answer it). OSError when nothing answered."""
        name = f"{request.name}.{request.qtype.lower()}.{client.label}.{dns_layout.EXPLAIN_ZONE}"
        question = WireQuestion(name, TYPE_TXT)
        packet = question.packet

        # A plain IPv4 socket: no name lookup of any kind, not even of the loopback address.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(self._timeout)
            sock.connect((_LOOPBACK, self._port))
            sock.sendall(_TCP_LENGTH.pack(len(packet)) + packet)
            (length,) = _TCP_LENGTH.unpack(self._receive(sock, _TCP_LENGTH.size))
            message = self._receive(sock, length)

        try:
            answer = question.answer(message)
            texts = answer.texts() if answer is not None and answer.rcode == RCODE_NOERROR else []
        except (IndexError, struct.error):
            return None
        return texts[0] if len(texts) == 1 else None

    @staticmethod
    def _receive(sock: socket.socket, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = sock.recv(count - len(data))
            if not chunk:
                raise OSError("the DNS server closed the connection")
            data += chunk
        return data


@dataclass(frozen=True)
class ExplainText:
    """The App's answer read back (docs/backend/dns-plugin.md, "Explain query"): the fields before the first item,
    the decision's records (a filter list's custom answer: "TYPE value" each), and each item's fields, its role under
    "role"."""

    fields: dict[str, str]
    items: list[dict[str, str]] = field(default_factory=list)
    records: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, strings: list[bytes]) -> ExplainText:
        """ValueError for strings that aren't this format of the answer."""
        pairs: list[list[str]] = []
        for raw in strings:
            text = raw.decode("ascii")
            if text.startswith(CONTINUATION) and pairs:
                pairs[-1][1] += text[len(CONTINUATION):]
                continue
            key, equals, value = text.partition("=")
            if not equals or not key:
                raise ValueError(f"not a key=value string: {text!r}")
            pairs.append([key, value])

        decoded = [(key, unquote_to_bytes(value).decode("utf-8")) for key, value in pairs]
        if not decoded or decoded[0] != ("v", ANSWER_FORMAT):
            raise ValueError("not this format of the explain answer")

        fields: dict[str, str] = {}
        items: list[dict[str, str]] = []
        records: list[str] = []
        for key, value in decoded:
            if key == "item":
                items.append({"role": value})
            elif items and key != "truncated":
                items[-1][key] = value
            elif key == "record":
                records.append(value)
            else:
                fields[key] = value
        return cls(fields, items, records)


class RuleFeature:
    """Which OptiGate feature wrote a policy rule, told by its shape: each rule source in controller/dns_rules.py
    writes a shape of its own (tests/test_dns_explain.py checks every source against the contract household)."""

    QUARANTINE = "quarantine"                # paused, locked out or not signed in: every name answers with the box
    DOMAINS = "domains"                      # a Domains-page site this device isn't granted (bump or splice)
    HTTPS_RECORDS = "https_records"          # every name's HTTPS record, withheld from a device the proxy decides for
    INTEGRATION = "integration"              # an integration's names (YouTube's, while it is Curated)
    INTEGRATION_PLAYER = "integration_player"  # the embed host the Watch page plays from
    CATEGORY_SCOPE = "category_scope"        # a player host lifted out of an unticked big category
    DOH_CANARY = "doh_canary"                # Firefox's DNS-over-HTTPS canary name
    DOH_PROVIDERS = "doh_providers"          # a DNS-over-HTTPS provider
    ALWAYS_ALLOW = "always_allow"            # an Always Allow entry
    FREED = "freed"                          # a name the household's lists blocked, freed while its category is idle

    @classmethod
    def of(cls, action: str, kind: str, value: str, report: str | None, block_page: bool, qtypes: str | None) -> str:
        if action == "nxdomain":
            return cls.DOH_CANARY
        if action == "strip_https":
            return cls.HTTPS_RECORDS
        if action == "deny":
            return cls._deny(kind, value, report, block_page)
        if qtypes is not None:
            return cls.INTEGRATION_PLAYER if kind == "exact" else cls.CATEGORY_SCOPE
        return cls.FREED if kind == "exact" else cls.ALWAYS_ALLOW

    @classmethod
    def _deny(cls, kind: str, value: str, report: str | None, block_page: bool) -> str:
        if report == dns_report_sync.REASON_HARD_DENY:
            return cls.DOMAINS
        if not block_page:
            return cls.DOH_PROVIDERS
        if kind == "regex" and value == dns_layout.QUARANTINE_MATCH_BODY:
            return cls.QUARANTINE
        return cls.INTEGRATION


class ExplainView:
    """GET /dns/explain's answer: the App's decision and items, with the household's names for its categories, lists
    and devices, the feature behind each policy rule, and the list lines behind each filter-list rule."""

    def __init__(self, conn: sqlite3.Connection, files: FilterListFiles) -> None:
        self._conn = conn
        self._files = files

    def build(self, request: ExplainRequest, client: ExplainClient, text: ExplainText) -> dict:
        lists = self._names("filter_lists", self._ids(text, "list") | self._ids(text, "by"))
        categories = self._names("categories", self._ids(text, "category"))
        items = [self._item(item, lists, categories) for item in text.items]
        self._add_lines(text.items, items)
        policy = text.fields.get("policy")
        return {
            "name": request.name,
            "qtype": request.qtype,
            "client": client.to_json(),
            "policy_version": None if policy == "none" else policy,
            "decision": {
                "kind": text.fields.get("kind"),
                "step": int(text.fields.get("step") or 0),
                "reason": text.fields.get("reason"),
                "block_page": text.fields.get("block_page") == "1",
                "category": self._named(text.fields.get("category"), categories),
                "list": self._named(text.fields.get("list"), lists),
                "address": text.fields.get("a"),
                "target": text.fields.get("target"),
                "records": text.records,
            },
            "items": items,
            "truncated": int(text.fields.get("truncated") or 0),
        }

    def _item(self, item: dict[str, str], lists: dict[int, str], categories: dict[int, str]) -> dict:
        listed = self._sourced(item, lists, categories)
        if "by" in item:
            listed["by_list"] = self._named(item["by"], lists)
        return listed

    def _sourced(self, item: dict[str, str], lists: dict[int, str], categories: dict[int, str]) -> dict:
        role = item["role"]
        if "rule" in item:
            return self._rule(item)
        if "category" in item:
            return {
                "role": role, "source": "category", "category": self._named(item["category"], categories),
                "entry": item["entry"], "regex": "regex" in item,
            }
        if "list" in item:
            listed = {
                "role": role, "list": self._named(item["list"], lists), "version": int(item["version"]),
                "lines": [], "lines_status": "unavailable",
            }
            if "entry" in item:
                flags = int(item["flags"])
                return {**listed, "source": "list_entry", "entry": item["entry"], "flags": {
                    "exact": bool(flags & hashed_set.FLAG_EXACT),
                    "allow": bool(flags & hashed_set.FLAG_ALLOW),
                    "important": bool(flags & hashed_set.FLAG_IMPORTANT),
                    "badfilter": bool(flags & hashed_set.FLAG_BADFILTER),
                }}
            text, options = self._rule_text(item["text"])
            return {**listed, "source": "list_line", "line": int(item["line"]), "text": text, "options": options}
        if "local" in item:
            return {"role": role, "source": "local_name", "entry": item["local"]}
        return {"role": role, "source": "safesearch", "engine": item["engine"], "host": item["host"]}

    @staticmethod
    def _rule_text(text: str) -> tuple[str, list[str]]:
        """A list rule as the card shows it: what it is for and its options' names. The DNS server gives a rule
        with options as its .rules line (common/filter_lists.RuleLine); any other text is the rule itself."""
        if "\t" not in text:
            return text, []
        try:
            rule = RuleLine.parse(text)
        except ValueError:
            return text, []
        return rule.value, [key for key, _value in rule.keys]

    @staticmethod
    def _rule(item: dict[str, str]) -> dict:
        kind, _, value = item["match"].partition(":")
        block_page = "block_page" in item
        qtypes = item.get("qtypes")
        return {
            "role": item["role"], "source": "rule", "rule": int(item["rule"]), "action": item["action"],
            "feature": RuleFeature.of(item["action"], kind, value, item.get("report"), block_page, qtypes),
            "match": {"kind": kind, "value": value}, "report": item.get("report"), "block_page": block_page,
            "qtypes": qtypes.split("|") if qtypes is not None else None,
        }

    def _add_lines(self, raw: list[dict[str, str]], items: list[dict]) -> None:
        """Each filter-list item's lines from its list's kept text, read once per list: "found", "changed" (the kept
        text is another version: the list was updated since) or "unavailable"."""
        by_list: dict[tuple[int, int], list[int]] = {}
        for index, item in enumerate(raw):
            if "list" in item:
                by_list.setdefault((int(item["list"]), int(item["version"])), []).append(index)

        for (list_id, version), indexes in by_list.items():
            entries = [(raw[i]["entry"], int(raw[i]["flags"])) for i in indexes if "entry" in raw[i]]
            rules = [int(raw[i]["line"]) for i in indexes if "line" in raw[i]]
            found = self._files.source_lines(list_id, version, entries, rules)
            if found is not None:
                status = "found"
            else:
                status = "changed" if self._files.source_version(list_id) is not None else "unavailable"
            for i in indexes:
                items[i]["lines_status"] = status
                if found is not None:
                    items[i]["lines"] = self._lines(found, raw[i])

    @staticmethod
    def _lines(found: SourceLines, item: dict[str, str]) -> list[dict]:
        if "entry" in item:
            numbers = found.entries.get((item["entry"], int(item["flags"])), ())
        else:
            number = found.rules.get(int(item["line"]))
            numbers = () if number is None else (number,)
        return [{"number": number, "text": found.text[number]} for number in numbers]

    @staticmethod
    def _ids(text: ExplainText, key: str) -> set[int]:
        values = [text.fields[key]] if key in text.fields else []
        values += [item[key] for item in text.items if key in item]
        return {int(value) for value in values}

    def _names(self, table: str, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        rows = self._conn.execute(f"SELECT id, name FROM {table} WHERE id IN ({marks})", tuple(ids)).fetchall()
        return {row["id"]: row["name"] for row in rows}

    @staticmethod
    def _named(value: str | None, names: dict[int, str]) -> dict | None:
        if value is None:
            return None
        return {"id": int(value), "name": names.get(int(value))}


class DnsExplain:
    """Check a name: asks the DNS App (ExplainLookup.from_env() unless a lookup is given) and explains its answer.
    Every way the App can fail to explain is a 503 of its own."""

    def __init__(self, conn: sqlite3.Connection, lookup: ExplainLookup | None = None) -> None:
        self._conn = conn
        self._lookup = lookup if lookup is not None else ExplainLookup.from_env()

    def view(self, args: Mapping[str, str]) -> dict:
        """GET /dns/explain: the App's decision for the request, explained."""
        request = ExplainRequest.from_args(args)
        client = ExplainClient.of(self._conn, request)
        text = self.answer(request, client)
        return ExplainView(self._conn, FilterListFiles(DNS_DIR)).build(request, client, text)

    def answer(self, request: ExplainRequest, client: ExplainClient) -> ExplainText:
        """The App's answer read back; ServiceError (503) when nothing answered or the App didn't explain."""
        try:
            strings = self._lookup.ask(request, client)
        except OSError:
            raise ServiceError(
                "dns.explain.unreachable", "The DNS server didn't answer. Health shows whether it is running.",
                status=503,
            ) from None

        try:
            text = ExplainText.parse(strings) if strings is not None else None
        except ValueError:
            text = None
        if text is None:
            raise ServiceError(
                "dns.explain.not_answered",
                "The DNS server answered, but the OptiGate DNS App didn't explain the name. "
                "Health shows whether the App is running.",
                status=503,
            )
        if text.fields.get("error") is not None:
            raise ServiceError(
                "dns.explain.failed",
                "The OptiGate DNS App couldn't explain this name; the technitium container's log says why.",
                status=503,
            )
        return text
