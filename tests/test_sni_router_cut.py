"""controller/sni_router_sync.py: a pattern that is new to sni-router's
list closes its open pass-through connections (internal #172).

HAProxy's admin socket is replaced by an in-memory stand-in with the same
command emulation test_controller_sni_router_sync.py uses over a real
socket, so these run on every platform (that file needs AF_UNIX).
"""
from __future__ import annotations

import pytest

import sni_router_sync
from test_controller_sni_router_sync import _FakeHAProxyAdmin, _insert_domain, _live


class _MemoryHAProxy(_FakeHAProxyAdmin):
    """The fake's state and command emulation, with no socket."""

    def __init__(self):
        self.received = []
        self.acls = {}
        self.show_stat = b""
        self.cut_reply = b"\n"
        self._pending = {}
        self._next_version = 1


@pytest.fixture
def memory_admin(monkeypatch):
    server = _MemoryHAProxy()

    class Client(sni_router_sync.HAProxyAdminClient):
        def command(self, line: str) -> str:
            server.received.append(line)
            return server.emulate(line).decode("utf-8")

    monkeypatch.setattr(sni_router_sync, "HAProxyAdminClient", Client)
    monkeypatch.setattr(sni_router_sync, "_check_relay_prerequisites", lambda: None)
    sni_router_sync._cut_pending.clear()
    yield "/nonexistent/haproxy-admin.sock", server
    sni_router_sync._cut_pending.clear()


CUT = sni_router_sync.CUT_PASSTHROUGH_COMMAND


def _cuts(server) -> int:
    return server.received.count(CUT)


def test_a_new_domain_closes_the_open_passthrough_connections(conn, tmp_path, memory_admin):
    """A connection opened before the domain was listed went straight out
    and HAProxy never looks at it again: it has to be closed so the device
    reconnects through Squid."""
    socket_path, server = memory_admin
    _insert_domain(conn, r"example\.com")
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 1  # the first lists are new too
    # After the commit: cut earlier, a device would reconnect straight out again.
    assert server.received.index(CUT) > max(
        i for i, c in enumerate(server.received) if c.startswith("commit acl"))

    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 1  # nothing new: nobody is disconnected every 30 s

    _insert_domain(conn, r"crunchyroll\.com")
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 2


def test_removing_a_domain_closes_nothing(conn, tmp_path, memory_admin):
    """Connections that go through Squid for a domain no longer listed do
    no harm, and pass-through ones were never affected."""
    socket_path, server = memory_admin
    _insert_domain(conn, r"example\.com")
    domain_id = _insert_domain(conn, r"crunchyroll\.com")
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    conn.execute("DELETE FROM domains WHERE id = ?", (domain_id,))
    conn.commit()
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 1


def test_a_changed_mode_between_bump_and_splice_closes_nothing(conn, tmp_path, memory_admin):
    socket_path, server = memory_admin
    domain_id = _insert_domain(conn, r"example\.com", mode="splice")
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    conn.execute("UPDATE domains SET mode = 'bump' WHERE id = ?", (domain_id,))
    conn.commit()
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 1


def test_a_trusted_domain_made_bump_closes_the_connections(conn, tmp_path, memory_admin):
    socket_path, server = memory_admin
    domain_id = _insert_domain(conn, r"example\.com", mode="trusted")
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    conn.execute("UPDATE domains SET mode = 'bump' WHERE id = ?", (domain_id,))
    conn.commit()
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 2


def test_a_cut_that_failed_is_tried_again_on_the_next_cycle(conn, tmp_path, memory_admin):
    """The list is committed by then, so the next cycle sees no
    difference; the cut must still be owed."""
    socket_path, server = memory_admin
    _insert_domain(conn, r"example\.com")
    server.cut_reply = b"No such server.\n\n"
    with pytest.raises(sni_router_sync.HAProxyAdminError):
        sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _live(server, tmp_path.as_posix(), "bump_splice_domains.lst")  # the list itself is in place

    server.cut_reply = b"\n"
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 2
    sni_router_sync.sync_once(conn, socket_path, tmp_path.as_posix())
    assert _cuts(server) == 2
