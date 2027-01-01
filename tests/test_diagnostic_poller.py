"""The diagnostic poller (internal #32): the host service's files, and the
dashboard's watcher (dashboard/diagnostic_poller_status.py) that turns its
heartbeat into a Health-page status and stop/recovery system events."""
from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

import pytest
import yaml

import diagnostic_poller_status as dps

REPO = Path(__file__).resolve().parent.parent
NOW = 1_800_000_000.0


def _beat(path: Path, age: float, iface: str = "enp1s0") -> Path:
    path.write_text(f"{int(NOW - age)} 2027-01-15T08:00:00Z {iface}\n")
    return path


def _events(conn):
    return conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'diagnostic_poller' ORDER BY id"
    ).fetchall()


def test_status_running_with_a_fresh_heartbeat(tmp_path):
    result = dps.status(_beat(tmp_path / "heartbeat", 12), now=NOW)
    assert result == {"state": "running", "age_seconds": 12, "last_heartbeat": "2027-01-15T08:00:00Z", "interface": "enp1s0"}


def test_status_stale_after_the_threshold(tmp_path):
    result = dps.status(_beat(tmp_path / "heartbeat", dps.STALE_AFTER_SECONDS + 1), now=NOW)
    assert result["state"] == "stale"
    assert result["age_seconds"] == dps.STALE_AFTER_SECONDS + 1


def test_status_not_installed_without_a_heartbeat_file(tmp_path):
    assert dps.status(tmp_path / "heartbeat", now=NOW)["state"] == "not_installed"


def test_a_garbled_heartbeat_counts_as_stale_not_missing(tmp_path):
    path = tmp_path / "heartbeat"
    path.write_text("")
    assert dps.status(path, now=NOW)["state"] == "stale"


def test_describe_age():
    assert dps.describe_age(45) == "45 seconds"
    assert dps.describe_age(600) == "10 minutes"
    assert dps.describe_age(13 * 3600) == "13 hours"
    assert dps.describe_age(3 * 86400) == "3 days"
    assert dps.describe_age(None) == "unknown"


def test_one_event_when_it_stops_and_one_when_it_recovers(conn, tmp_path):
    path = tmp_path / "heartbeat"
    state = dps.check_once(conn, None, _beat(path, 5), now=NOW)
    assert state == "running" and _events(conn) == []

    state = dps.check_once(conn, state, _beat(path, 600), now=NOW)
    state = dps.check_once(conn, state, _beat(path, 660), now=NOW)  # still down: no second row
    assert state == "stale"
    rows = _events(conn)
    assert [r["severity"] for r in rows] == ["error"]
    assert "no heartbeat for 10 minutes" in rows[0]["message"]

    state = dps.check_once(conn, state, _beat(path, 3), now=NOW)
    assert state == "running"
    assert [r["severity"] for r in _events(conn)] == ["error", "recovery"]


def test_a_poller_already_down_when_the_dashboard_starts_is_reported(conn, tmp_path):
    dps.check_once(conn, None, _beat(tmp_path / "heartbeat", 5000), now=NOW)
    assert [r["severity"] for r in _events(conn)] == ["error"]


def test_not_installed_never_logs_events(conn, tmp_path):
    state = dps.check_once(conn, None, tmp_path / "heartbeat", now=NOW)
    dps.check_once(conn, state, tmp_path / "heartbeat", now=NOW)
    assert _events(conn) == []


def test_start_checks_immediately_and_stops_cleanly(conn, tmp_path, wait_until):
    path = tmp_path / "heartbeat"
    path.write_text("100 1970-01-01T00:01:40Z enp1s0\n")  # decades stale
    stop = threading.Event()
    thread = dps.start(path, interval=0.05, stop_event=stop)
    try:
        assert wait_until(lambda: _events(conn))
    finally:
        stop.set()
        thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert len(_events(conn)) == 1


# ---- the host service's files -------------------------------------------

SCRIPT = REPO / "diagnostic-poller" / "optigate-diagnostic-poller.sh"
UNIT = (REPO / "diagnostic-poller" / "optigate-diagnostic-poller.service").read_text()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_poller_script_is_valid_bash():
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True)
    assert result.returncode == 0, result.stderr


def test_poller_samples_what_diagnosed_past_incidents_and_heartbeats():
    script = SCRIPT.read_text()
    for needle in ("/proc/net/softnet_stat", "rx_missed_errors", "rx_dropped", "tx_errors",
                   "/proc/loadavg", "conntrack -S", 'HEARTBEAT="$STATE_DIR/heartbeat"',
                   'mv -f "$HEARTBEAT.tmp" "$HEARTBEAT"'):
        assert needle in script
    # Runs as root under systemd: no sudo (the old script's `sudo -n`
    # silently logged an empty conntrack section as a non-root user).
    assert "sudo" not in script


def test_unit_restarts_forever_starts_at_boot_and_is_confined():
    for needle in ("Restart=always", "WantedBy=multi-user.target", "ExecStart=/usr/local/bin/optigate-diagnostic-poller.sh",
                   "StateDirectory=optigate/diagnostics", "StateDirectoryMode=0755", "LogsDirectory=optigate",
                   "ProtectSystem=strict", "NoNewPrivileges=yes", "CapabilityBoundingSet=CAP_NET_ADMIN",
                   # internal #34: its own account, holding just the one capability
                   "User=optigate-diag", "AmbientCapabilities=CAP_NET_ADMIN", "ProtectKernelTunables=yes",
                   "UMask=0022"):
        assert needle in UNIT


def test_service_account_is_created_by_setup():
    sysusers = (REPO / "diagnostic-poller" / "optigate-diag.sysusers.conf").read_text(encoding="utf-8")
    assert "u optigate-diag - " in sysusers and "/usr/sbin/nologin" in sysusers
    setup = (REPO / "setup.sh").read_text(encoding="utf-8")
    assert setup.index("systemd-sysusers /etc/sysusers.d/optigate-diag.conf") < setup.index(
        "systemctl enable --now optigate-diagnostic-poller.service")


def test_dashboard_reads_the_heartbeat_read_only():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
    assert "/var/lib/optigate/diagnostics:/diagnostics:ro" in compose["services"]["dashboard"]["volumes"]
    assert dps.HEARTBEAT_PATH == Path("/diagnostics") / "heartbeat"


def test_dashboard_reads_the_poller_log_read_only():
    """Live NIC monitoring reads the log (internal #148); never writes it."""
    import nic_live_recorder

    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
    assert "/var/log/optigate:/diagnostics-log:ro" in compose["services"]["dashboard"]["volumes"]
    assert nic_live_recorder.LOG_PATH == Path("/diagnostics-log") / "diagnostic-poller.log"


def test_setup_installs_and_enables_the_service():
    setup = (REPO / "setup.sh").read_text()
    assert "install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/optigate-diagnostic-poller.sh" in setup
    assert "systemctl enable --now optigate-diagnostic-poller.service" in setup


def test_runbook_kill_switch_names_only_the_interception_services():
    runbook = " ".join((REPO / "docs" / "server" / "g1-runbook.md").read_text(encoding="utf-8").split())
    assert "docker compose --profile interception stop arp-worker nftables-manager controller" in runbook


# ---- the forwarding-path readings (added 2026-09-25) --------------------

def _run_lib(tmp_path, body: str, stdin: str = "") -> str:
    """Source the poller script as a library (OG_DIAG_LIB=1 stops before its
    loop) and run `body` with `stdin`."""
    script = SCRIPT.as_posix()
    cmd = (
        f'export OG_DIAG_LIB=1 OG_DIAG_LOG_DIR="{(tmp_path / "log").as_posix()}" '
        f'OG_DIAG_STATE_DIR="{(tmp_path / "state").as_posix()}"; source "{script}"; {body}'
    )
    result = subprocess.run(["bash", "-c", cmd], input=stdin, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


NFT_FILTER = """table ip filter {
\tchain DOCKER-FORWARD {
\t\tcounter packets 111599 bytes 106657250 jump DOCKER-CT
\t\tcounter packets 46525 bytes 9724100 jump DOCKER-INTERNAL
\t}

\tchain FORWARD {
\t\ttype filter hook forward priority filter; policy drop;
\t\tcounter packets 7062382 bytes 8277197308 jump DOCKER-USER
\t\tcounter packets 111599 bytes 106657250 jump DOCKER-FORWARD
\t}

\tchain DOCKER-USER {
\t\tct mark 0x00000001 counter packets 4250761 bytes 4820743329 accept comment "optigate: allow marked connections"
\t}
}
"""


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_forward_counters_are_parsed_and_the_policy_drops_derived(tmp_path):
    out = _run_lib(tmp_path, 'parse_forward_counters; echo "$REPLY"', NFT_FILTER)
    assert out == "7062382/4250761/111599/2700022"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_forward_counters_report_a_dash_when_the_chains_are_missing(tmp_path):
    assert _run_lib(tmp_path, 'parse_forward_counters; echo "$REPLY"', "") == "-"
    partial = "table ip filter {\n\tchain FORWARD {\n\t\tcounter packets 10 bytes 5 jump DOCKER-USER\n\t}\n}\n"
    assert _run_lib(tmp_path, 'parse_forward_counters; echo "$REPLY"', partial) == "10/-/-/-"


CONNTRACK = """\
tcp      6 431902 ESTABLISHED src=192.168.1.71 dst=128.116.116.3 sport=61379 dport=443 src=128.116.116.3 dst=192.168.1.71 sport=443 dport=61379 [ASSURED] mark=1 use=1
udp      17 104 src=192.168.1.71 dst=192.168.1.1 sport=55820 dport=53 src=192.168.1.200 dst=192.168.1.71 sport=5354 dport=55820 [ASSURED] mark=0 use=1
tcp      6 1 SYN_SENT src=192.168.1.71 dst=20.201.192.52 sport=61384 dport=443 [UNREPLIED] src=20.201.192.52 dst=192.168.1.71 sport=443 dport=61384 mark=1 use=1
tcp      6 118 SYN_SENT src=192.168.1.71 dst=128.116.114.3 sport=64766 dport=443 [UNREPLIED] src=128.116.114.3 dst=192.168.1.71 sport=443 dport=64766 mark=1 use=1
udp      17 7 src=192.168.1.200 dst=224.0.0.251 sport=40184 dport=5353 [UNREPLIED] src=224.0.0.251 dst=192.168.1.200 sport=5353 dport=40184 mark=0 use=1
udp      17 3 src=192.168.1.69 dst=224.0.0.251 sport=5353 dport=5353 [UNREPLIED] src=224.0.0.251 dst=192.168.1.69 sport=5353 dport=5353 mark=1 use=1
udp      17 23 src=192.168.1.40 dst=255.255.255.255 sport=32885 dport=9999 [UNREPLIED] src=255.255.255.255 dst=192.168.1.40 sport=9999 dport=32885 mark=1 use=1
tcp      6 300 ESTABLISHED src=192.168.1.30 dst=192.168.1.200 sport=50000 dport=3130 src=127.0.0.1 dst=192.168.1.30 sport=3130 dport=50000 [ASSURED] mark=0 use=1
udp      17 20 src=192.168.1.10 dst=8.8.8.8 sport=50001 dport=27015 [UNREPLIED] src=8.8.8.8 dst=192.168.1.10 sport=27015 dport=50001 mark=1 use=1
tcp      6 200 ESTABLISHED src=192.168.1.32 dst=93.184.216.34 sport=50002 dport=443 src=93.184.216.34 dst=192.168.1.32 sport=443 dport=50002 [ASSURED] mark=0 use=1
tcp      6 200 ESTABLISHED src=::1 dst=::1 sport=1 dport=2 src=::1 dst=::1 sport=2 dport=1 [ASSURED] mark=0 use=1
"""


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("awk") is None, reason="needs bash and awk")
def test_flow_summary_flags_only_forwarded_problem_flows(tmp_path):
    out = _run_lib(tmp_path, 'summarize_flows " 127.0.0.1 192.168.1.200 "', CONNTRACK)
    # .71: two unreplied SYNs (its DNS redirect, reply src = the box, is not forwarded);
    # .10: an unreplied unicast UDP flow; .32: a forwarded flow with no mark.
    # Multicast/broadcast, the box's own flows, the Squid redirect for .30 and IPv6 are left out.
    assert sorted(out.split()) == sorted([
        "192.168.1.71:syn=2,udp0=0,mark0=0",
        "192.168.1.10:syn=0,udp0=1,mark0=0",
        "192.168.1.32:syn=0,udp0=0,mark0=1",
    ])


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("awk") is None, reason="needs bash and awk")
def test_flow_summary_is_a_dash_when_all_is_well(tmp_path):
    healthy = CONNTRACK.splitlines()[0] + "\n"
    assert _run_lib(tmp_path, 'summarize_flows " 127.0.0.1 "', healthy) == "-"


def test_poller_records_forwarding_link_and_gap_readings():
    script = SCRIPT.read_text()
    for needle in ("nft list table ip filter", "conntrack -L", "fwd=$fwd", "link=$link", "ctn=$ctn", "GAP no sample for",
                   "carrier_changes", "nf_conntrack_count"):
        assert needle in script
    assert "sudo" not in script


TC_QDISC = """qdisc fq_codel 0: root refcnt 2 limit 10240p flows 1024 quantum 1514 target 5ms interval 100ms memory_limit 32Mb ecn drop_batch 64 
 Sent 10175896789 bytes 9749692 pkt (dropped 0, overlimits 0 requeues 140137) 
 backlog 0b 0p requeues 140137
"""


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_qdisc_requeues_are_parsed(tmp_path):
    assert _run_lib(tmp_path, 'parse_requeues; echo "$REPLY"', TC_QDISC) == "140137"
    assert _run_lib(tmp_path, 'parse_requeues; echo "$REPLY"', "") == "?"


def test_poller_records_packet_byte_and_tx_queue_counters():
    script = SCRIPT.read_text()
    for needle in ("rxp=$rxp", "rxb=$rxb", "txp=$txp", "txb=$txb", "bql=$bql", "rq=$rq",
                   "byte_queue_limits/inflight", "tc -s qdisc show dev"):
        assert needle in script
    assert "sudo" not in script
