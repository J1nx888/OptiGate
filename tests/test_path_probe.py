"""The path probe (diagnostic-poller/optigate-path-probe.sh): the box's own gateway, internet and TCP
reachability, logged second by second when it goes wrong."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "diagnostic-poller" / "optigate-path-probe.sh"
UNIT = (REPO / "diagnostic-poller" / "optigate-path-probe.service").read_text(encoding="utf-8")

PING_OK = """PING 192.168.1.1 (192.168.1.1) 56(84) bytes of data.
64 bytes from 192.168.1.1: icmp_seq=1 ttl=64 time=2.13 ms

--- 192.168.1.1 ping statistics ---
1 packets transmitted, 1 received, 0% packet loss, time 0ms
"""
PING_LOSS = """PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.

--- 1.1.1.1 ping statistics ---
1 packets transmitted, 0 received, 100% packet loss, time 0ms
"""


def _run(tmp_path, body: str, stdin: str = "") -> str:
    cmd = f'export OG_PROBE_LIB=1 OG_PROBE_LOG_DIR="{(tmp_path / "log").as_posix()}"; source "{SCRIPT.as_posix()}"; {body}'
    result = subprocess.run(["bash", "-c", cmd], input=stdin, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_script_is_valid_bash():
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_ping_output_is_parsed(tmp_path):
    assert _run(tmp_path, 'parse_ping_ms; echo "$REPLY"', PING_OK) == "2.13"
    assert _run(tmp_path, 'parse_ping_ms; echo "$REPLY"', PING_LOSS) == "LOSS"
    assert _run(tmp_path, 'parse_ping_ms; echo "$REPLY"', "") == "LOSS"
    assert _run(tmp_path, 'parse_ping_ms; echo "$REPLY"', "64 bytes from x: icmp_seq=1 ttl=64 time=12 ms\n") == "12"
    assert _run(tmp_path, 'parse_ping_ms; echo "$REPLY"', "64 bytes from x: icmp_seq=1 ttl=64 time=0.048 ms\n") == "0.048"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_tenths_conversion_and_formatting(tmp_path):
    body = 'for v in 2.13 12 0.048 LOSS 105.97; do to_tenths "$v"; printf "%s " "$REPLY"; done; fmt_tenths 84; echo "$REPLY"'
    assert _run(tmp_path, body) == "21 120 0 -1 1059 8.4"


def test_unit_restarts_forever_starts_at_boot_and_is_confined():
    for needle in ("Restart=always", "WantedBy=multi-user.target", "ExecStart=/usr/local/bin/optigate-path-probe.sh",
                   "LogsDirectory=optigate", "ProtectSystem=strict", "NoNewPrivileges=yes",
                   # internal #34: unprivileged account holding only ping's capability
                   "User=optigate-diag", "UMask=0022",
                   "AmbientCapabilities=CAP_NET_RAW", "CapabilityBoundingSet=CAP_NET_RAW"):
        assert needle in UNIT


def test_script_only_reads_and_probes():
    script = SCRIPT.read_text(encoding="utf-8")
    for needle in ("ping -n -c 1 -W 1", "/dev/tcp/", "getent ahostsv4", "BAD gw=", "SUM cycles="):
        assert needle in script
    assert "sudo" not in script


def test_setup_installs_and_enables_the_probe():
    setup = (REPO / "setup.sh").read_text(encoding="utf-8")
    assert "install -m 755 diagnostic-poller/optigate-path-probe.sh /usr/local/bin/optigate-path-probe.sh" in setup
    assert "systemctl enable --now optigate-path-probe.service" in setup
