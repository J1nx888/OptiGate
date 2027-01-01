"""Asks the network whether an address is really in use, for controller/move_verifier.py."""
from __future__ import annotations

import select
import socket

import discovery

_ECHO_REQUEST_TYPE = 8
_ECHO_REPLY_TYPE = 0
_ICMP_HEADER_BYTES = 8
_ANY_PORT = 0
_ECHO_TIMEOUT_SECONDS = 3.0


class AddressProbe:
    """Three questions about one address. ARP can be answered for an address a device has left;
    an ICMP echo needs a host that really has the address."""

    def __init__(self, echo_timeout_seconds: float = _ECHO_TIMEOUT_SECONDS) -> None:
        if echo_timeout_seconds <= 0:
            raise ValueError("AddressProbe needs a positive echo timeout")

        self._echo_timeout_seconds = echo_timeout_seconds

    def confirmed_now(self, ip: str, mac: str) -> bool:
        """Whether the kernel holds `ip` at `mac` as verified at this moment. A nudge sends no ARP
        for an entry still REACHABLE, so such an entry records no new sighting. Raises when the
        table can't be read, so the caller decides again on its next pass."""
        return any(state in discovery.CONFIRMED_STATES for state in self._kernel_states(ip, mac))

    def still_known(self, ip: str, mac: str) -> bool:
        """Whether the kernel has `ip` at `mac` in any state but failed. Once a nudge's probes have had
        time to run out (about 8 s), that means `mac` answered, even if the entry has expired since."""
        return bool(self._kernel_states(ip, mac))

    @staticmethod
    def _kernel_states(ip: str, mac: str) -> list[str]:
        entries = discovery.parse_ip_neigh_output(discovery.run_ip_neigh_show())

        return [state for entry_ip, entry_mac, state in entries if entry_ip == ip and entry_mac == mac]

    def answers_echo(self, ip: str) -> bool:
        """One ICMP echo through an unprivileged datagram socket. False covers no answer and a host
        that doesn't allow the socket (the net.ipv4.ping_group_range sysctl)."""
        request = bytes([_ECHO_REQUEST_TYPE]) + bytes(_ICMP_HEADER_BYTES - 1)

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as sock:
                sock.sendto(request, (ip, _ANY_PORT))
                ready, _, _ = select.select([sock], [], [], self._echo_timeout_seconds)

                if not ready:
                    return False

                return sock.recv(_ICMP_HEADER_BYTES)[0] == _ECHO_REPLY_TYPE
        except OSError:
            return False
