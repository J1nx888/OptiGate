#!/usr/bin/env python3
"""DNS messages on the wire (RFC 1035 section 4) for the box's own small lookups: a question as a query packet,
and a response's code and answer records. common/destination_check.py reads A records with it over UDP; the
dashboard's Check a name (dashboard/services/dns_explain.py) reads the OptiGate DNS App's TXT answer over TCP.
No sockets here: the callers send and receive.
"""
from __future__ import annotations

import secrets
import socket
import struct
from dataclasses import dataclass

TYPE_A = 1
TYPE_TXT = 16
CLASS_IN = 1
RCODE_NOERROR = 0
RCODE_NXDOMAIN = 3

_HEADER = struct.Struct("!HHHHHH")
_COUNTS = struct.Struct("!HHHH")
_QUESTION_TAIL = struct.Struct("!HH")
_RECORD_HEADER = struct.Struct("!HHIH")
_MAX_LABEL = 63
_FLAG_RESPONSE = 1 << 15
_FLAG_RECURSION_DESIRED = 1 << 8
_RCODE_MASK = 15
_POINTER_BITS = 192  # a label length with both top bits set is a compression pointer
_POINTER_SIZE = 2
_IPV4_SIZE = 4
_QUERY_ID_BITS = 16
_STRING_LENGTH_SIZE = 1


class WireName:
    """A domain name as length-prefixed labels ending in a zero byte (RFC 1035 3.1)."""

    @staticmethod
    def encode(name: str) -> bytes:
        """ValueError for an empty label or a label over 63 bytes."""
        out = b""
        for label in name.split("."):
            raw = label.encode("idna") if label else b""
            if not raw or len(raw) > _MAX_LABEL:
                raise ValueError(f"bad DNS name: {name!r}")
            out += bytes([len(raw)]) + raw
        return out + b"\x00"

    @staticmethod
    def skip(message: bytes, position: int) -> int:
        """The position right after the name that starts at `position`; IndexError when the message ends first."""
        while True:
            length = message[position]
            if length & _POINTER_BITS == _POINTER_BITS:
                return position + _POINTER_SIZE
            if length == 0:
                return position + 1
            position += 1 + length


@dataclass(frozen=True)
class WireRecord:
    """One answer record: its type and its data."""

    rtype: int
    data: bytes


@dataclass(frozen=True)
class WireAnswer:
    """A response's code and its answer records, in order."""

    rcode: int
    records: tuple[WireRecord, ...]

    @classmethod
    def parse(cls, message: bytes, query_id: int) -> WireAnswer | None:
        """None when `message` isn't a response to `query_id`; IndexError or struct.error when it is cut short."""
        if len(message) < _HEADER.size:
            return None

        rid, flags, qdcount, ancount = _COUNTS.unpack(message[:_COUNTS.size])
        if rid != query_id or not flags & _FLAG_RESPONSE:
            return None

        position = _HEADER.size
        for _ in range(qdcount):
            position = WireName.skip(message, position) + _QUESTION_TAIL.size

        records = []
        for _ in range(ancount):
            position = WireName.skip(message, position)
            rtype, _rclass, _ttl, length = _RECORD_HEADER.unpack(message[position:position + _RECORD_HEADER.size])
            position += _RECORD_HEADER.size
            data = message[position:position + length]
            if len(data) != length:
                raise IndexError("the message ends inside a record")
            records.append(WireRecord(rtype, data))
            position += length

        return cls(flags & _RCODE_MASK, tuple(records))

    def addresses(self) -> set[str]:
        """The addresses of its A records."""
        return {
            socket.inet_ntoa(record.data)
            for record in self.records
            if record.rtype == TYPE_A and len(record.data) == _IPV4_SIZE
        }

    def texts(self) -> list[list[bytes]]:
        """Each TXT record's character-strings (RFC 1035 3.3.14), in order; IndexError for a record cut short."""
        found = []
        for record in self.records:
            if record.rtype != TYPE_TXT:
                continue

            strings, position = [], 0
            while position < len(record.data):
                length = record.data[position]
                start = position + _STRING_LENGTH_SIZE
                text = record.data[start:start + length]
                if len(text) != length:
                    raise IndexError("a TXT record ends inside a character-string")
                strings.append(text)
                position = start + length
            found.append(strings)
        return found


class WireQuestion:
    """One question of the IN class with its query id (random unless given), as a query packet that asks for
    recursion, and the reading of a response to it. A name that isn't a DNS name raises ValueError."""

    def __init__(self, name: str, rtype: int, query_id: int | None = None) -> None:
        self._name = WireName.encode(name)
        self._rtype = rtype
        self._id = secrets.randbits(_QUERY_ID_BITS) if query_id is None else query_id

    @property
    def query_id(self) -> int:
        return self._id

    @property
    def packet(self) -> bytes:
        header = _HEADER.pack(self._id, _FLAG_RECURSION_DESIRED, 1, 0, 0, 0)
        return header + self._name + _QUESTION_TAIL.pack(self._rtype, CLASS_IN)

    def answer(self, message: bytes) -> WireAnswer | None:
        """WireAnswer.parse for this question's id."""
        return WireAnswer.parse(message, self._id)
