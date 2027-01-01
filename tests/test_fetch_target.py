"""common/fetch_target.py: which URLs OptiGate itself may fetch (internal #102, internal #463)."""
from __future__ import annotations

import pytest

from fetch_target import FetchTarget, PublicConnector


@pytest.mark.parametrize("url", [
    "https://raw.githubusercontent.com/v2fly/domain-list-community/master/data/category-ads",
    "http://lists.example/list.txt",
    "https://8.8.8.8/list.txt",
    "https://[2001:4860:4860::8888]/list.txt",
], ids=["github", "plain-http", "public-v4", "public-v6"])
def test_a_public_address_may_be_fetched(url):
    assert FetchTarget(url).is_public()


@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "ftp://lists.example/list.txt",
    "data:text/plain,example.com",
    "https://",
    "https://localhost/list.txt",
    "https://box.localhost/list.txt",
    "http://127.0.0.1:5380/api",
    "http://127.1/list.txt",
    "http://2130706433/list.txt",
    "http://0x7f000001/list.txt",
    "http://0x7f.1/list.txt",
    "http://017700000001/list.txt",
    "http://192.168.1.200/admin",
    "http://10.1/list.txt",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.64.0.1/list.txt",
    "http://0.0.0.0/list.txt",
    "http://224.0.0.1/list.txt",
    "http://[::1]/list.txt",
    "http://[::ffff:127.0.0.1]/list.txt",
    "http://[fd00::1]/list.txt",
    "http://[::1/list.txt",
    "http://127%2E0%2E0%2E1/list.txt",
    "http://lists%2Eexample/list.txt",
    "http://\uff11\uff12\uff17.0.0.1/list.txt",
    "http://127\u30020.0.1/list.txt",
], ids=[
    "file", "ftp", "data", "no-host", "localhost", "dot-localhost", "loopback", "short-loopback",
    "decimal-loopback", "hex-loopback", "hex-dotted-loopback", "octal-loopback", "lan", "short-lan",
    "link-local", "shared", "unspecified", "multicast", "v6-loopback", "v4-mapped-loopback", "v6-private",
    "broken-v6", "encoded-loopback", "encoded-name", "wide-digits", "ideographic-dot",
])
def test_anything_else_is_refused(url):
    assert not FetchTarget(url).is_public()


class FakeNetwork:
    """socket.getaddrinfo() and create_connection() for one name; `down` addresses refuse."""

    def __init__(self, *addresses: str, down: tuple[str, ...] = ()) -> None:
        self._addresses = addresses
        self._down = down
        self.tried: list[tuple[str, int]] = []

    def resolve(self, _host, port, type=0):
        return [(None, type, 6, "", (address, port)) for address in self._addresses]

    def connect(self, address, _timeout, _source):
        self.tried.append(address)
        if address[0] in self._down:
            raise ConnectionRefusedError("refused")
        return f"connected to {address[0]}"

    def connector(self) -> PublicConnector:
        return PublicConnector(self.resolve, self.connect)


def test_a_connection_goes_to_an_address_that_was_checked():
    network = FakeNetwork("8.8.8.8", "8.8.4.4", down=("8.8.8.8",))
    assert network.connector().connect(("lists.example", 443), 5) == "connected to 8.8.4.4"
    assert network.tried == [("8.8.8.8", 443), ("8.8.4.4", 443)]


@pytest.mark.parametrize("addresses", [
    ("127.0.0.1",), ("192.168.1.200",), ("::1",), ("::ffff:10.0.0.1",), ("8.8.8.8", "10.0.0.1"), (),
], ids=["loopback", "lan", "v6-loopback", "v4-mapped", "one-of-two", "none"])
def test_a_name_with_a_private_address_is_never_connected_to_gh764(addresses):
    network = FakeNetwork(*addresses)
    with pytest.raises(OSError, match="resolves to a private address"):
        network.connector().connect(("lists.example", 443), 5)
    assert network.tried == []


def test_the_last_problem_is_reported_when_no_address_answers():
    with pytest.raises(ConnectionRefusedError):
        FakeNetwork("8.8.8.8", down=("8.8.8.8",)).connector().connect(("lists.example", 443), 5)
