#!/usr/bin/env python3
"""Whether OptiGate itself may fetch a URL: category and filter-list
downloads, their includes and redirects (internal #102, internal #463).

A host that is an address is read the way the resolver reads it, so
127.1, 2130706433 and 0x7f000001 are all loopback. What a name resolves to
is checked when it is connected to: PublicConnector.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class FetchTarget:
    """One URL to fetch server-side. Public means http(s), a host that
    isn't localhost, and no address outside the public internet."""

    SCHEMES = ("http", "https")
    LOCALHOST = "localhost"

    def __init__(self, url: str) -> None:
        try:
            parts = urlsplit(url or "")
            self._scheme = parts.scheme.lower()
            self._host = (parts.hostname or "").lower()
        except ValueError:
            self._scheme = self._host = ""

    def is_public(self) -> bool:
        if self._scheme not in self.SCHEMES or not self._host:
            return False
        # urllib decodes %2E, and turns other scripts' digits and dots into plain ones, after this check.
        if "%" in self._host or not self._host.isascii():
            return False
        if self._host == self.LOCALHOST or self._host.endswith(f".{self.LOCALHOST}"):
            return False

        address = self._address()
        return address is None or self.is_public_address(address)

    @staticmethod
    def is_public_address(address: IpAddress) -> bool:
        if address.version == 6 and address.ipv4_mapped:
            address = address.ipv4_mapped
        return address.is_global and not address.is_multicast

    def _address(self) -> IpAddress | None:
        """The host as an address, in any spelling the resolver accepts; None for a name."""
        try:
            return ipaddress.ip_address(self._host)
        except ValueError:
            try:
                return ipaddress.IPv4Address(socket.inet_aton(self._host))
            except OSError:
                return None


class PublicConnector:
    """Opens a connection to a name that resolves only to public addresses, and to one of the addresses
    it checked, so a second lookup can't answer with another (DNS rebinding)."""

    def __init__(self, resolve=socket.getaddrinfo, connect=socket.create_connection) -> None:
        self._resolve = resolve
        self._connect = connect

    def connect(self, address: tuple[str, int], timeout: float, source_address=None) -> socket.socket:
        """socket.create_connection()'s signature, which http.client calls."""
        host, port = address
        found = [entry[4][0] for entry in self._resolve(host, port, type=socket.SOCK_STREAM)]
        if not found or not all(FetchTarget.is_public_address(ipaddress.ip_address(ip)) for ip in found):
            raise OSError(f"{host} resolves to a private address")

        problem: OSError | None = None
        for ip in found:
            try:
                return self._connect((ip, port), timeout, source_address)
            except OSError as exc:
                problem = exc
        raise problem
