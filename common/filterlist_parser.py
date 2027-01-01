#!/usr/bin/env python3
"""Parses an adblock-style filter list (AdGuard's DNS filter, uBlock Origin's lists) into the rules a
DNS server applies, with AdGuard Home's meaning (adguard-dns.io/kb/general/dns-filtering-syntax) and
uBlock Origin's whole-name options (github.com/gorhill/uBlock/wiki/Static-filter-syntax):

  ||host^             host and every subdomain                -> suffix
  |host^, host        exactly host                            -> exact
  0.0.0.0 host ...    exactly each host (null-address hosts)  -> exact
  1.2.3.4 host ...    exactly each host, answered with 1.2.3.4 -> exact, rewrite
  .host^              subdomains of host, not host itself     -> regex
  ||a*b.example^      wildcard host                           -> regex
  /regex/             names the regex matches                 -> regex
  ||1.2.3.4^          answers containing that address (IPv4 or IPv6) -> ip
  @@...               the same, as an exception
  $important          outranks a plain exception; @@...$important outranks it
  $badfilter          disables the rule it names in this list, and stays as a rule that disables it in the others
  $all, $doc          the whole name: a browser blocks the page, a DNS server the name
  *$to=a.example|b.example        each listed name and its subdomains (also ||prefix.$to=prefix.net|...)
  $to=~a.example, $denyallow=...  spares those names and their subdomains
  $to=a.example (other patterns)  narrows the rule to those names
  $dnstype, $client, $ipaddress   only for those query types, clients, or answers
  $dnsrewrite, $empty             a custom answer
  $reason=..., $match-case, $_    annotations, ignored

A rule's DNS options are kept in FilterRule.modifiers, each value in the one form the rules file writes
(common/filter_lists.py). Every other line that isn't a comment is skipped and counted under one reason
(SKIP_REASONS: the first in that order that applies); with diagnostics=True each is listed with its line
number. Comments (!, #, [...]), !#if/!#else/!#endif lines and hosts-file noise (127.0.0.1 localhost) are
ignored without counting. A line whose number is in `excluded` (common/filterlist_preprocess.py: a !#if
left it out) counts as excluded instead of as a rule or a skip. Pure: no I/O.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field, replace
from typing import Collection, Iterator, NamedTuple, Protocol

import plain_number
from filterlist_preprocess import INCLUDE_LINE

# Why a line was skipped. A line with more than one reason counts under the first in this order.
SKIP_REASONS = (
    "cosmetic", "url_path", "page_context", "resource_type", "response_modifier", "client_tag",
    "cname_scope", "unknown_modifier", "bad_modifier", "bad_regex", "engine_regex", "include_local",
    "unknown_client",
)
# The diagnostics reason of a line a !#if condition left out, which isn't a skip.
EXCLUDED = "excluded"

# A rule's options as the rules file writes them: each at most once, in this order.
RULE_KEYS = ("dnstype", "denyallow", "to", "client", "ipaddress", "rewrite", "badfilter")

# $dnstype names and their numbers (IANA's DNS parameters); TYPE<n> names any other.
RECORD_TYPES = {
    "A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "MX": 15, "TXT": 16, "AAAA": 28, "SRV": 33,
    "NAPTR": 35, "DS": 43, "RRSIG": 46, "NSEC": 47, "DNSKEY": 48, "SVCB": 64, "HTTPS": 65, "ANY": 255,
    "CAA": 257,
}
_TYPE_NUMBER = re.compile(r"TYPE([1-9][0-9]{0,4})")
_MAX_TYPE = 65535

# A custom answer's response codes, and the record types it can answer with.
REWRITE_CODES = ("NOERROR", "NXDOMAIN", "REFUSED", "SERVFAIL")
REWRITE_TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "PTR", "SRV")
_NOERROR = "NOERROR"
_MAX_PORT = 65535

# $ipaddress's keywords: the private ranges rebinding protection uses, and the loopback ranges.
ADDRESS_KEYWORDS = ("lan", "loopback")

# ##, #@#, #$#, #@$#, #?#, #@?#, #%#, #@%#, #$?#, #@$?# (cosmetic and scriptlet rules) and $$, $@$ (HTML).
_COSMETIC = re.compile(r"#@?(?:\$\??|\?|%)?#|\$@?\$")
_NULL_ADDRESSES = {"0.0.0.0", "127.0.0.1", "::", "::1"}
# Addresses in a home network: the ranges the DNS App's rebinding protection keeps resolved answers out of
# (AnswerAddress.IsPrivate). A fetched list's custom answer may never send a name to one.
_HOME_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "224.0.0.0/4", "255.255.255.255/32", "::1/128", "fc00::/7", "fe80::/10",
))
# IPv6 ranges .NET writes with an IPv4 tail where Python writes hex: IPv4-compatible and IPv4-translated addresses.
_DOTTED_IPV6 = (ipaddress.ip_network("::/96"), ipaddress.ip_network("::ffff:0:0:0/96"))
# So are ISATAP addresses, in any network: these are their fifth and sixth groups.
_ISATAP_GROUPS = ["0000", "5efe"]
_HOSTS_NOISE = {"localhost", "localhost.localdomain", "local", "broadcasthost", "ip6-localhost", "ip6-loopback"}
# A name whose labels don't end in "-": ||abc- (no ^) is a prefix match on longer names, not the name abc-.
_HOST = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?(?:\.[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?)*")
_WILDCARD_HOST = re.compile(r"[a-z0-9_.*-]+")
# ||name. matches every name with a label run starting "name." (a prefix rule); $to can turn it into names.
_PREFIX = re.compile(r"\|\|([a-z0-9_.-]+)\.")
# The regex of a rule for every name: a pattern without a name that an option makes a rule (*$denyallow=...).
EVERY_NAME = "(?i)."
# What a rules-file value may never hold: the file's field and line separators.
_SEPARATORS = ("\t", "\r", "\n")

# Regex constructs Python accepts but the plugin's .NET non-backtracking engine refuses: lookarounds,
# atomic groups, conditionals, Python's (?P...) groups and backreferences. uBlock Origin's lists carry a
# few lookaheads; the AdGuard DNS filter, written for RE2, carries none.
_UNSUPPORTED_REGEX = re.compile(r"\(\?(?:[=!>(]|<[=!]|P[<=>])|\\[1-9]|\\k<")

# AdGuard's DNS options (OptionReader). Each can make a rule of a pattern without a name (*$denyallow=...).
_DNS_OPTIONS = frozenset({"client", "dnstype", "denyallow", "dnsrewrite", "ipaddress", "empty"})

# What each option means at the DNS layer. Any option not named here is an unknown_modifier.
_WHOLE_NAME = frozenset({"all", "doc", "document"})
_ANNOTATIONS = frozenset({"reason", "match-case"})  # and $_, $__, ...: uBlock Origin's no-op
_OPTION_REASONS = {
    **dict.fromkeys(
        ("domain", "from", "top", "1p", "first-party", "3p", "third-party", "strict1p", "strict3p",
         "strict-first-party", "strict-third-party", "method", "header", "app", "stealth", "urlblock"),
        "page_context",
    ),
    **dict.fromkeys(
        ("script", "image", "stylesheet", "css", "xmlhttprequest", "xhr", "subdocument", "frame", "media",
         "font", "object", "object-subrequest", "ping", "beacon", "websocket", "webrtc", "other", "popup",
         "popunder", "inline-script", "inline-font", "network"),
        "resource_type",
    ),
    **dict.fromkeys(
        ("redirect", "redirect-rule", "rewrite", "removeparam", "queryprune", "csp", "permissions", "replace",
         "urlskip", "uritransform", "urltransform", "mp4", "cookie", "hls", "jsonprune", "xmlprune",
         "referrerpolicy", "removeheader"),
        "response_modifier",
    ),
    **dict.fromkeys(
        ("elemhide", "ehide", "generichide", "ghide", "specifichide", "shide", "genericblock", "content",
         "jsinject", "extension"),
        "cosmetic",
    ),
    "ctag": "client_tag",
    "cname": "cname_scope",
}


@dataclass(frozen=True)
class Modifiers:
    """A rule's DNS options, each in the rules file's canonical form ("" when absent). `rewrite` is None
    when absent, and "" only on an exception: it turns off every custom answer for the name."""

    dnstype: str = ""
    denyallow: str = ""
    to: str = ""
    client: str = ""
    ipaddress: str = ""
    rewrite: str | None = None
    badfilter: bool = False

    @property
    def keyed(self) -> bool:
        """Whether the rule needs a rules-file line: any option but badfilter."""
        return any((self.dnstype, self.denyallow, self.to, self.client, self.ipaddress)) or self.rewrite is not None

    def fields(self) -> tuple[tuple[str, str], ...]:
        """(key, value) for each option the rule has, in RULE_KEYS order."""
        texts = (self.dnstype, self.denyallow, self.to, self.client, self.ipaddress)
        pairs = [(key, text) for key, text in zip(RULE_KEYS, texts) if text]
        if self.rewrite is not None:
            pairs.append(("rewrite", self.rewrite))
        if self.badfilter:
            pairs.append(("badfilter", ""))
        return tuple(pairs)


PLAIN = Modifiers()


@dataclass(frozen=True)
class FilterRule:
    allow: bool
    match: str        # "suffix" | "exact" | "regex" | "ip"
    value: str        # lower-case host, a (?i) regex body, or an address (IPv4 dotted, IPv6 compressed)
    important: bool
    line: int = field(default=0, compare=False)  # its line in the list's text, from 1; 0 for a line read on its own
    modifiers: Modifiers = PLAIN


class ClientNames(Protocol):
    """Resolves a $client name to OptiGate's references (common/client_refs.ClientDirectory)."""

    def refs(self, name: str) -> tuple[str, ...]: ...


class Addresses:
    """An address or a network as the rules file writes one: IPv4 dotted, IPv6 compressed and never scoped,
    an IPv4-mapped IPv6 address as its IPv4 address, a network with its host bits cleared."""

    @classmethod
    def text(cls, value: str) -> str | None:
        if "%" in value:
            return None
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return None
        if address.version == 6 and address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return None if cls._dotted_tail(address) else str(address)

    @classmethod
    def network(cls, value: str) -> str | None:
        if "/" not in value or "%" in value:
            return None
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            return None
        address = network.network_address
        if cls._dotted_tail(address) or (address.version == 6 and address.ipv4_mapped is not None):
            return None
        return str(network)

    @staticmethod
    def _dotted_tail(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        """Whether the DNS App writes the address with a dotted tail (::1.2.3.4), so no one text fits both sides."""
        if address.version == 4:
            return False
        if address.exploded.split(":")[4:6] == _ISATAP_GROUPS:
            return True
        return int(address) > 1 and any(address in network for network in _DOTTED_IPV6)

    @classmethod
    def of_version(cls, value: str, version: int) -> str | None:
        """The address as written, only if it is one of that IP version (an IPv4-mapped address isn't IPv6)."""
        written = cls.text(value)
        if written is None or ipaddress.ip_address(written).version != version:
            return None
        return written

    @staticmethod
    def is_ipv6(value: str) -> bool:
        return ":" in value


class Names:
    """Host names as rules write them: lower case, labels of letters, digits, "_" and inner "-"."""

    @staticmethod
    def is_name(text: str) -> bool:
        return bool(_HOST.fullmatch(text))

    @classmethod
    def joined(cls, items: list[str]) -> str | None:
        """Names of two labels or more, ascending and |-separated; None if any isn't one."""
        if not all(cls.is_name(item) and "." in item for item in items):
            return None
        return "|".join(sorted(set(items)))


class Rewrite:
    """$dnsrewrite's value in both forms, as the canonical RCODE;TYPE;VALUE the rules file writes."""

    @staticmethod
    def points_home(rewrite: str | None) -> bool:
        """Whether a canonical answer gives a home-network address (0.0.0.0 and ::, which block, don't)."""
        if rewrite is None:
            return False
        code, record_type, value = rewrite.split(";", 2)
        if code != _NOERROR or record_type not in ("A", "AAAA"):
            return False
        address = ipaddress.ip_address(value)
        if address.is_unspecified:
            return False
        return any(address in network for network in _HOME_NETWORKS)

    @classmethod
    def canonical(cls, value: str, allow: bool) -> str | None:
        """The canonical form, or None for a value the DNS server can't answer with. An empty value turns
        off every custom answer on an exception, and is an empty answer otherwise."""
        value = value.strip()
        if not value:
            return "" if allow else f"{_NOERROR};;"
        if ";" in value:
            return cls._full(value)

        keyword = value.upper()
        if keyword in REWRITE_CODES:
            return f"{keyword};;"
        address = Addresses.text(value)
        if address is not None:
            return cls._record("AAAA" if Addresses.is_ipv6(address) else "A", address)
        return cls._record("CNAME", value)

    @classmethod
    def _full(cls, value: str) -> str | None:
        parts = value.split(";", 2)
        if len(parts) != 3:
            return None

        code, record_type, data = parts[0].strip().upper(), parts[1].strip().upper(), parts[2].strip()
        if code not in REWRITE_CODES:
            return None
        if not record_type:
            return f"{code};;" if not data else None
        if code != _NOERROR:
            return None
        return cls._record(record_type, data)

    @classmethod
    def _record(cls, record_type: str, data: str) -> str | None:
        written = cls._data(record_type, data)
        return None if written is None else f"{_NOERROR};{record_type};{written}"

    @classmethod
    def _data(cls, record_type: str, data: str) -> str | None:
        if any(separator in data for separator in _SEPARATORS):
            return None
        if record_type in ("A", "AAAA"):
            return Addresses.of_version(data, 6 if record_type == "AAAA" else 4)
        if record_type in ("CNAME", "PTR"):
            return cls._name(data)
        if record_type == "MX":
            return cls._numbered(data, 1)
        if record_type == "SRV":
            return cls._numbered(data, 3)
        if record_type == "TXT":
            return data or None
        return None

    @staticmethod
    def _name(data: str) -> str | None:
        name = data.lower().rstrip(".")
        return name if Names.is_name(name) else None

    @classmethod
    def _numbered(cls, data: str, numbers: int) -> str | None:
        """MX's "<preference> <name>" or SRV's "<priority> <weight> <port> <name>", numbers 0-65535."""
        parts = data.split()
        values = [plain_number.parse(part) for part in parts[:-1]]
        if len(values) != numbers or any(value is None or value > _MAX_PORT for value in values):
            return None
        name = cls._name(parts[-1])
        return None if name is None else " ".join([*(str(value) for value in values), name])


class OptionReader:
    """A rule's DNS options read into Modifiers: each at most once and never negated, else bad_modifier;
    $client names resolve through `clients`, and a name nobody has is unknown_client."""

    def __init__(self, clients: ClientNames | None, allow: bool) -> None:
        self._clients = clients
        self._allow = allow
        self._values: dict[str, str] = {}

    def read(self, name: str, value: str, negated: bool) -> str | None:
        """Takes one option (its value as written); the reason the line can't be a rule, or None."""
        if negated or name in self._values:
            return "bad_modifier"

        if name == "empty":
            if value:
                return "bad_modifier"
            written: str | None = f"{_NOERROR};;"
        elif name == "dnsrewrite":
            written = Rewrite.canonical(value, self._allow)
        elif name == "dnstype":
            written = self._dnstype(value)
        elif name == "denyallow":
            written = Names.joined(value.lower().split("|"))
        elif name == "ipaddress":
            written = self._ipaddress(value.lower())
        else:
            return self._client(value)

        if written is None:
            return "bad_modifier"
        self._values[name] = written
        return None

    def modifiers(self) -> Modifiers | str:
        """The options read, or bad_modifier for a combination that can't be applied."""
        answers = [key for key in ("empty", "dnsrewrite") if key in self._values]
        if len(answers) > 1 or (answers and "ipaddress" in self._values):
            return "bad_modifier"
        rewrite = self._values.get(answers[0]) if answers else None
        return Modifiers(
            dnstype=self._values.get("dnstype", ""),
            denyallow=self._values.get("denyallow", ""),
            client=self._values.get("client", ""),
            ipaddress=self._values.get("ipaddress", ""),
            rewrite=rewrite,
        )

    @staticmethod
    def _dnstype(value: str) -> str | None:
        listed: set[int] = set()
        excluded: set[int] = set()
        for item in value.upper().split("|"):
            negated = item.startswith("~")
            number = OptionReader._type_number(item.removeprefix("~"))
            if number is None:
                return None
            (excluded if negated else listed).add(number)
        if listed:
            return "|".join(str(number) for number in sorted(listed))
        return "|".join(f"~{number}" for number in sorted(excluded))

    @staticmethod
    def _type_number(name: str) -> int | None:
        if name in RECORD_TYPES:
            return RECORD_TYPES[name]
        match = _TYPE_NUMBER.fullmatch(name)
        if match is None or int(match.group(1)) > _MAX_TYPE:
            return None
        return int(match.group(1))

    @staticmethod
    def _ipaddress(value: str) -> str | None:
        if value in ADDRESS_KEYWORDS:
            return value
        return Addresses.text(value)

    def _client(self, value: str) -> str | None:
        items = ClientItems(value).items()
        if not items:
            return "bad_modifier"

        included: set[str] = set()
        excluded: set[str] = set()
        for negated, item in items:
            refs = self._resolve(item)
            if not refs:
                return "unknown_client"
            (excluded if negated else included).update(refs)

        self._values["client"] = "|".join([*sorted(included), *(f"~{ref}" for ref in sorted(excluded))])
        return None

    def _resolve(self, item: str) -> tuple[str, ...]:
        address = Addresses.text(item)
        if address is not None:
            return (address,)
        network = Addresses.network(item)
        if network is not None:
            return (network,)
        if self._clients is None:
            return ()
        return self._clients.refs(item)


class ClientItems:
    """$client's |-separated items as (excluded, text): a "~" before an item (or its quotes) excludes it,
    '...' or "..." quote a name, and "\\" escapes the next character."""

    def __init__(self, value: str) -> None:
        self._value = value

    def items(self) -> list[tuple[bool, str]] | None:
        """The items, or None for an unclosed quote or an empty item."""
        items: list[tuple[bool, str]] = []
        current: list[str] = []
        negated = False
        quote = None
        escaped = False
        for char in self._value:
            if escaped:
                current.append(char)
                escaped = False
            elif char == "\\":
                escaped = True
            elif quote:
                if char == quote:
                    quote = None
                else:
                    current.append(char)
            elif char in "\"'" and not current:
                quote = char
            elif char == "~" and not current and not negated:
                negated = True
            elif char == "|":
                if not self._add(items, negated, current):
                    return None
                current, negated = [], False
            else:
                current.append(char)
        if quote or escaped or not self._add(items, negated, current):
            return None
        return items

    @staticmethod
    def _add(items: list[tuple[bool, str]], negated: bool, current: list[str]) -> bool:
        text = "".join(current).strip()
        if not text:
            return False
        items.append((negated, text))
        return True


class Diagnostic(NamedTuple):
    """A line that is neither a rule nor a comment: its number (from 1), its stripped text, and why
    (a SKIP_REASONS code, or EXCLUDED)."""

    number: int
    text: str
    reason: str


@dataclass
class ParsedList:
    """A list's rules, its skipped lines by reason, how many lines a !#if left out and, when asked for,
    a Diagnostic for each skipped or excluded line."""

    rules: list[FilterRule] = field(default_factory=list)
    skipped_by: dict[str, int] = field(default_factory=dict)
    excluded: int = 0
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def skipped(self) -> int:
        """Every skipped line, whatever its reason."""
        return sum(self.skipped_by.values())


@dataclass(frozen=True)
class _Reading:
    """What one line is: rules, the text of the rule a $badfilter cancels, a skip reason, or nothing."""

    rules: tuple[FilterRule, ...] = ()
    badfilter: str | None = None
    reason: str | None = None

    @property
    def empty(self) -> bool:
        return not self.rules and self.badfilter is None and self.reason is None


_NOTHING = _Reading()


class LineReader:
    """Reads one line of a list, on its own. `clients` resolves $client names (none: every name is unknown). A
    fetched list's custom answer that gives a home-network address is bad_modifier: a list the household
    subscribes to may never send a name into the home network."""

    def __init__(self, clients: ClientNames | None = None, fetched: bool = False) -> None:
        self._clients = clients
        self._fetched = fetched

    def read(self, line: str) -> _Reading:
        if not line:
            return _NOTHING
        if INCLUDE_LINE.match(line):
            return _Reading(reason="include_local")  # an include reaching the parser wasn't followed
        if line.startswith(("!", "[")):
            return _NOTHING
        parts = line.split()
        if len(parts) >= 2 and self._is_address(parts[0]):
            return self._hosts_line(parts)  # before the cosmetic check: "0.0.0.0 a.example ## note" is a hosts line
        if self._cosmetic(line):
            return _Reading(reason="cosmetic")
        if line.startswith("#"):
            return _NOTHING
        return self._rule(line)

    @staticmethod
    def _cosmetic(line: str) -> bool:
        """A cosmetic, scriptlet or HTML rule. A line starting with "#" is one only when it starts with
        the marker and a selector follows (###ad is; "## Title" and "########" are comments)."""
        match = _COSMETIC.search(line)
        if match is None:
            return False
        if not line.startswith("#"):
            return True
        rest = line[match.end():]
        return match.start() == 0 and rest[:1] not in ("", " ", "\t") and any(c.isalnum() for c in rest)

    @staticmethod
    def _is_address(text: str) -> bool:
        try:
            ipaddress.ip_address(text)
        except ValueError:
            return False
        return True

    def _hosts_line(self, parts: list[str]) -> _Reading:
        """0.0.0.0 a.example b.example: each name exactly. A real address answers with it instead; a scoped
        or IPv4-mapped one can't be an answer."""
        modifiers = PLAIN
        if parts[0] not in _NULL_ADDRESSES:
            address = Addresses.text(parts[0])
            if address is None or address != str(ipaddress.ip_address(parts[0])):
                return _Reading(reason="bad_modifier")
            record_type = "AAAA" if Addresses.is_ipv6(address) else "A"
            modifiers = Modifiers(rewrite=f"{_NOERROR};{record_type};{address}")
            if self._fetched and Rewrite.points_home(modifiers.rewrite):
                return _Reading(reason="bad_modifier")

        rules = []
        for host in parts[1:]:
            host = host.lower().rstrip(".")
            if host.startswith("#"):
                break  # an inline comment ends the line
            if host in _HOSTS_NOISE or not _HOST.fullmatch(host):
                continue
            rules.append(FilterRule(False, "exact", host, False, modifiers=modifiers))
        return _Reading(rules=tuple(rules))

    def _rule(self, line: str) -> _Reading:
        allow = line.startswith("@@")
        body = line[2:] if allow else line
        pattern, options = self._split(body)

        reasons: set[str] = set()
        reader = OptionReader(self._clients, allow)
        important = badfilter = whole_name = types = dns_option = False
        targets: list[str] | None = None
        kept: list[str] = []
        for option in options:
            lowered = option.lower()
            written_name, _, written_value = option.partition("=")
            name, _, value = lowered.partition("=")
            negated = name.startswith("~")
            name = name.lstrip("~").strip()
            if name != "badfilter" or negated or value:
                kept.append(lowered)

            if name in _DNS_OPTIONS:
                dns_option = True
                reason = reader.read(name, self._unescaped(written_value) if name == "dnsrewrite" else value, negated)
                if reason is not None:
                    reasons.add(reason)
                continue

            known = _OPTION_REASONS.get(name, "unknown_modifier")
            if name in ("important", "badfilter") and not negated and not value:
                important = important or name == "important"
                badfilter = badfilter or name == "badfilter"
            elif name in _WHOLE_NAME and not negated and not value:
                whole_name = True
            elif known == "resource_type" and not negated and not value:
                types = True  # a type list that also names the page ($doc,popup) still covers the name
            elif name == "to" and not negated:
                targets = value.split("|")
            elif name in _ANNOTATIONS or (name and not name.strip("_")):
                continue
            else:
                reasons.add("resource_type" if name in _WHOLE_NAME else known)
        if types and not whole_name:
            reasons.add("resource_type")

        modifiers = reader.modifiers()
        if isinstance(modifiers, str):
            reasons.add(modifiers)
            modifiers = PLAIN
        elif self._fetched and not allow and Rewrite.points_home(modifiers.rewrite):
            reasons.add("bad_modifier")

        rules, reason = self._names(pattern, targets, dns_option, modifiers, allow, important)
        if reason is not None:
            reasons.add(reason)
        if reasons:
            return _Reading(reason=min(reasons, key=SKIP_REASONS.index))
        if badfilter:
            marked = tuple(replace(rule, modifiers=replace(rule.modifiers, badfilter=True)) for rule in rules)
            return _Reading(rules=marked, badfilter=("@@" if allow else "") + pattern + ("$" + ",".join(kept) if kept else ""))
        return _Reading(rules=rules)

    @staticmethod
    def _unescaped(value: str) -> str:
        """An option's value without the backslashes that escaped its commas and quotes."""
        return re.sub(r"\\(.)", r"\1", value)

    def _names(
        self, pattern: str, targets: list[str] | None, dns_option: bool, modifiers: Modifiers, allow: bool,
        important: bool,
    ) -> tuple[tuple[FilterRule, ...], str | None]:
        """The pattern's rules with their options, or why it has none. $to's names replace a pattern that
        covers them all, its ~ names are spared (denyallow), and on any other pattern it narrows the rule (to).
        A pattern without a name is a rule only through $to's names or a DNS option (*$denyallow=...):
        *$ipaddress=<address> is that answer-address rule, any other a rule for every name."""
        everything = not pattern.strip("|^*")
        spared: list[str] = []
        if targets is not None:
            listed = [target for target in targets if not target.startswith("~")]
            spared = [target[1:] for target in targets if target.startswith("~")]
            if Names.joined([*listed, *spared] or [""]) is None:
                # name.* entities, /regex/ targets and top-level domains alone; a pattern that is no name counts first
                own = None if everything else self._pattern(pattern, allow, important)[1]
                return (), own or "bad_modifier"
            if spared:
                modifiers = replace(modifiers, denyallow=Names.joined([*spared, *self._split_names(modifiers.denyallow)]))
            if listed and self._covers(pattern, listed, everything):
                return tuple(FilterRule(allow, "suffix", target, important, modifiers=modifiers) for target in listed), None
            if listed:
                modifiers = replace(modifiers, to=Names.joined(listed))

        if everything:
            if not (dns_option or spared):
                return (), "url_path"
            address = Addresses.text(modifiers.ipaddress) if modifiers.ipaddress else None
            if address is not None and not (modifiers.to or modifiers.denyallow):
                return (FilterRule(allow, "ip", address, important, modifiers=replace(modifiers, ipaddress="")),), None
            return (FilterRule(allow, "regex", EVERY_NAME, important, modifiers=modifiers),), None

        rules, reason = self._pattern(pattern, allow, important)
        if reason is not None:
            return (), reason
        answer_rule = rules[0].match == "ip"
        if answer_rule and (modifiers.ipaddress or modifiers.rewrite is not None or modifiers.to or modifiers.denyallow):
            return (), "bad_modifier"  # an answer-address rule decides on the answer, whatever the name
        return tuple(replace(rule, modifiers=modifiers) for rule in rules), None

    @staticmethod
    def _split_names(text: str) -> list[str]:
        return text.split("|") if text else []

    @staticmethod
    def _covers(pattern: str, targets: list[str], everything: bool) -> bool:
        """Whether the pattern takes in every target: * or ||prefix. with names starting "prefix."."""
        prefix = _PREFIX.fullmatch(pattern.lower())
        return everything or bool(prefix and all(target.startswith(prefix.group(1) + ".") for target in targets))

    def _pattern(self, pattern: str, allow: bool, important: bool) -> tuple[tuple[FilterRule, ...], str | None]:
        if pattern.startswith("/") and pattern.endswith("/") and len(pattern) > 2:
            return self._regex(pattern[1:-1], allow, important)

        if pattern.startswith("||"):
            found = self._host(pattern[2:].rstrip("|").rstrip("^"))
        elif pattern.startswith("|"):
            host = pattern[1:].rstrip("|").rstrip("^").lower()
            found = ("exact", host) if _HOST.fullmatch(host) else "url_path"
        elif pattern.startswith(".") and pattern.endswith("^"):
            host = pattern[1:-1].lower()
            found = ("regex", r"(?i)\." + re.escape(host) + "$") if _HOST.fullmatch(host) else "url_path"
        else:
            host = pattern.rstrip("^").lower()
            found = ("exact", host) if _HOST.fullmatch(host) else "url_path"

        if isinstance(found, str):
            return (), found
        return (FilterRule(allow, found[0], found[1], important),), None

    @staticmethod
    def _host(text: str) -> tuple[str, str] | str:
        """(match, value) for the host part of a ||...^ rule, or the skip reason. A host ending in "."
        without a "^" (||abc.) is a prefix match, which a name lookup can't express as a suffix."""
        host = text.strip().lower()
        if host.endswith("."):
            return "url_path"
        bare = host.removeprefix("[").removesuffix("]")
        if LineReader._is_address(bare):
            address = Addresses.text(bare)
            return ("ip", address) if address is not None else "url_path"  # a scoped address reaches no other device
        if "*" in host:
            if not _WILDCARD_HOST.fullmatch(host):
                return "url_path"
            body = r"\.".join(re.escape(label).replace(r"\*", ".*") for label in host.split("."))
            return "regex", r"(?i)(?:^|\.)(?:" + body + r")$"
        return ("suffix", host) if _HOST.fullmatch(host) else "url_path"

    def _regex(self, body: str, allow: bool, important: bool) -> tuple[tuple[FilterRule, ...], str | None]:
        if any(True for _ in self._slashes(body, 0)):
            return (), "url_path"  # a "/" outside a class: it describes web addresses, never a name
        if "\t" in body:
            return (), "bad_regex"  # the rules file's fields are tab-separated
        try:
            re.compile(body)
        except (re.error, RecursionError, OverflowError):  # also: too many nested groups, a count too large
            return (), "bad_regex"
        if _UNSUPPORTED_REGEX.search(body):
            return (), "engine_regex"
        return (FilterRule(allow, "regex", body if body.startswith("(?i)") else "(?i)" + body, important),), None

    def _split(self, body: str) -> tuple[str, list[str]]:
        """(pattern, options) of a rule without its @@. A /regex/ may hold "$" and escaped slashes."""
        end = -1
        if body.startswith("/"):
            end = next((index for index, escaped in self._slashes(body, 1) if not escaped), -1)
        if end > 0 and body[end + 1:end + 2] in ("", "$"):
            pattern, options = body[: end + 1], body[end + 2:]
        else:
            pattern, _, options = body.partition("$")
        return pattern, [option.strip() for option in self._options(options) if option.strip()]

    @staticmethod
    def _slashes(text: str, start: int) -> Iterator[tuple[int, bool]]:
        """(index, escaped) of every "/" in `text` from `start` that isn't inside a [...] class."""
        in_class = escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if escaped:
                escaped = False
                if char == "/" and not in_class:
                    yield index, True
            elif char == "\\":
                escaped = True
            elif in_class:
                in_class = char != "]"
            elif char == "[":
                in_class = True
            elif char == "/":
                yield index, False

    @staticmethod
    def _options(text: str) -> list[str]:
        """`text` split at its commas, except escaped ones and those inside a quoted value ("..." or '...'
        right after =, | or the ~ that excludes a $client name)."""
        options: list[str] = []
        current: list[str] = []
        quote = None
        escaped = False
        for index, char in enumerate(text):
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif quote:
                quote = None if char == quote else quote
            elif char in "\"'" and text[index - 1:index] in ("=", "|", "~"):
                quote = char
            elif char == ",":
                options.append("".join(current))
                current = []
                continue
            current.append(char)
        options.append("".join(current))
        return options


class FilterListParser:
    """Reads a whole list: its rules after $badfilter, in order and with their lines, its skips by reason and its
    excluded lines. `excluded` holds the numbers of the lines a !#if left out; diagnostics=True lists every
    skipped or excluded line; `clients` resolves $client names; `fetched` marks a list with an address. An
    allowlist turns every rule into an exception (AdGuard's "allowlists" are written as blocking rules). A
    $badfilter's own rules come last, marked, so the DNS server can cancel the same rule in the other lists."""

    def __init__(
        self, *, allowlist: bool = False, excluded: Collection[int] = (), diagnostics: bool = False,
        clients: ClientNames | None = None, fetched: bool = False,
    ) -> None:
        self._allowlist = allowlist
        self._excluded = frozenset(excluded)
        self._diagnostics = diagnostics
        self._reader = LineReader(clients, fetched)

    def parse(self, text: str) -> ParsedList:
        out = ParsedList()
        pending: list[tuple[str, FilterRule]] = []
        badfilters: set[str] = set()
        badfilter_rules: list[FilterRule] = []
        for number, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            reading = self._reader.read(line)
            if reading.empty:
                continue

            if number in self._excluded:
                out.excluded += 1
                self._note(out, number, line, EXCLUDED)
            elif reading.reason is not None:
                self._skip(out, number, line, reading.reason)
            elif reading.badfilter is not None:
                badfilters.add(reading.badfilter)
                badfilter_rules.extend(self._as_listed(replace(rule, line=number)) for rule in reading.rules)
            else:
                pending.extend((line, self._as_listed(replace(rule, line=number))) for rule in reading.rules)

        out.rules = [rule for line, rule in pending if line not in badfilters] + badfilter_rules
        out.diagnostics.sort()
        return out

    def _as_listed(self, rule: FilterRule) -> FilterRule:
        """An exception list (AdGuard's allowlists, written as blocking rules) makes every rule an exception."""
        return replace(rule, allow=True) if self._allowlist and not rule.allow else rule

    def _skip(self, out: ParsedList, number: int, line: str, reason: str) -> None:
        out.skipped_by[reason] = out.skipped_by.get(reason, 0) + 1
        self._note(out, number, line, reason)

    def _note(self, out: ParsedList, number: int, line: str, reason: str) -> None:
        if self._diagnostics:
            out.diagnostics.append(Diagnostic(number, line, reason))
