"""The host tuning check: the poller writes a `tuning` report, the dashboard shows it and logs drift.

Added 2026-09-25: after a power-cycle the two conntrack sysctls were silently not in effect for hours
(the internal development log, "2026-09-25 night"), and downloads slowly choked with nothing flagging it."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import host_tuning_status as hts

REPO = Path(__file__).resolve().parent.parent
NOW = 1_800_000_000.0

GOOD = """{epoch} 2026-09-25T22:00:00Z
net.netfilter.nf_conntrack_tcp_be_liberal 1 1 ok
net.netfilter.nf_conntrack_checksum 0 0 ok
net.core.netdev_max_backlog 5000 5000 ok
rps_cpus f f ok
generic-receive-offload off off ok
"""
DRIFT = """{epoch} 2026-09-25T22:00:00Z
net.netfilter.nf_conntrack_tcp_be_liberal 1 0 BAD
net.netfilter.nf_conntrack_checksum 0 1 BAD
net.core.netdev_max_backlog 5000 5000 ok
"""


def _write(path: Path, template: str, age: float = 3) -> Path:
    path.write_text(template.format(epoch=int(NOW - age)), encoding="utf-8")
    return path


def _events(conn):
    return conn.execute("SELECT severity, message FROM system_events WHERE source = 'host_tuning' ORDER BY id").fetchall()


def test_status_ok_when_every_setting_matches(tmp_path):
    result = hts.status(_write(tmp_path / "tuning", GOOD), now=NOW)
    assert result["state"] == "ok"
    assert len(result["checks"]) == 5 and result["bad"] == []
    assert result["checked_at"] == "2026-09-25T22:00:00Z"


def test_status_drift_names_the_wrong_settings_and_marks_the_conntrack_pair_critical(tmp_path):
    result = hts.status(_write(tmp_path / "tuning", DRIFT), now=NOW)
    assert result["state"] == "drift"
    assert [c["name"] for c in result["bad"]] == [
        "net.netfilter.nf_conntrack_tcp_be_liberal", "net.netfilter.nf_conntrack_checksum"]
    assert all(c["critical"] and c["effect"] for c in result["bad"])
    assert [c["critical"] for c in result["checks"] if c["ok"]] == [False]


def test_status_stale_not_installed_and_garbled(tmp_path):
    assert hts.status(_write(tmp_path / "tuning", GOOD, age=hts.STALE_AFTER_SECONDS + 5), now=NOW)["state"] == "stale"
    assert hts.status(tmp_path / "nope", now=NOW)["state"] == "not_installed"
    path = tmp_path / "tuning"
    path.write_text("", encoding="utf-8")
    assert hts.status(path, now=NOW)["state"] == "stale"
    path.write_text("not-a-number x\nnet.core.a 1 1 ok\n", encoding="utf-8")
    assert hts.status(path, now=NOW)["state"] == "stale"


def test_malformed_lines_are_skipped_not_fatal(tmp_path):
    path = tmp_path / "tuning"
    path.write_text(f"{int(NOW - 2)} t\nonly two\nname 1 1 maybe\nnet.core.a 1 1 ok\n", encoding="utf-8")
    result = hts.status(path, now=NOW)
    assert result["state"] == "ok" and len(result["checks"]) == 1


def test_one_event_when_it_drifts_and_one_when_it_recovers(conn, tmp_path):
    path = tmp_path / "tuning"
    state = hts.check_once(conn, None, _write(path, GOOD), now=NOW)
    assert state == "ok" and _events(conn) == []

    state = hts.check_once(conn, state, _write(path, DRIFT), now=NOW)
    state = hts.check_once(conn, state, _write(path, DRIFT), now=NOW)  # still drifted: no second row
    assert state == "drift"
    rows = _events(conn)
    assert [r["severity"] for r in rows] == ["error"]
    assert "nf_conntrack_tcp_be_liberal is 0, should be 1" in rows[0]["message"]
    assert "sudo systemctl restart optigate-nic-tuning.service" in rows[0]["message"]
    assert "urgent" in rows[0]["message"]

    state = hts.check_once(conn, state, _write(path, GOOD), now=NOW)
    assert state == "ok"
    assert [r["severity"] for r in _events(conn)] == ["error", "recovery"]


def test_drift_already_present_when_the_dashboard_starts_is_reported(conn, tmp_path):
    hts.check_once(conn, None, _write(tmp_path / "tuning", DRIFT), now=NOW)
    assert [r["severity"] for r in _events(conn)] == ["error"]


def test_a_stale_report_keeps_an_open_incident_open(conn, tmp_path):
    path = tmp_path / "tuning"
    state = hts.check_once(conn, None, _write(path, DRIFT), now=NOW)
    state = hts.check_once(conn, state, _write(path, DRIFT, age=600), now=NOW)  # poller went quiet
    assert state == "drift"
    state = hts.check_once(conn, state, _write(path, DRIFT), now=NOW)
    assert [r["severity"] for r in _events(conn)] == ["error"]  # not re-reported


def test_not_installed_never_logs_events(conn, tmp_path):
    state = hts.check_once(conn, None, tmp_path / "tuning", now=NOW)
    hts.check_once(conn, state, tmp_path / "tuning", now=NOW)
    assert _events(conn) == []


# ---- the poller side --------------------------------------------------------

SCRIPT = REPO / "diagnostic-poller" / "optigate-diagnostic-poller.sh"


def _run_lib(tmp_path, body: str, stdin: str = "") -> str:
    cmd = (f'export OG_DIAG_LIB=1 OG_DIAG_LOG_DIR="{(tmp_path / "log").as_posix()}" '
           f'OG_DIAG_STATE_DIR="{(tmp_path / "state").as_posix()}"; source "{SCRIPT.as_posix()}"; {body}')
    result = subprocess.run(["bash", "-c", cmd], input=stdin, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_poller_verdict_lines_and_parsers(tmp_path):
    assert _run_lib(tmp_path, 'tuning_line a 1 1; echo "$REPLY"') == "a 1 1 ok"
    assert _run_lib(tmp_path, 'tuning_line a 1 0; echo "$REPLY"') == "a 1 0 BAD"
    ethtool_k = "Features for x:\ngeneric-receive-offload: off\ntcp-segmentation-offload: on\n\ttx-tcp-segmentation: off\n"
    assert _run_lib(tmp_path, 'parse_ethtool_feature generic-receive-offload; echo "$REPLY"', ethtool_k) == "off"
    assert _run_lib(tmp_path, 'parse_ethtool_feature tcp-segmentation-offload; echo "$REPLY"', ethtool_k) == "on"
    assert _run_lib(tmp_path, 'parse_ethtool_feature nothing-here; echo "$REPLY"', ethtool_k) == "?"
    coalesce = "Coalesce parameters for x:\nrx-usecs:\t50\nrx-frames:\t8\ntx-usecs:\t0\n"
    assert _run_lib(tmp_path, 'parse_ethtool_coalesce rx-usecs; echo "$REPLY"', coalesce) == "50"
    assert _run_lib(tmp_path, 'parse_ethtool_coalesce rx-frames; echo "$REPLY"', coalesce) == "8"
    eee = "EEE settings for x:\n\tEEE status: disabled\n\tTx LPI: 12 (us)\n"
    assert _run_lib(tmp_path, 'parse_ethtool_eee; echo "$REPLY"', eee) == "disabled"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_poller_report_has_a_header_and_one_line_per_sysctl(tmp_path):
    out = _run_lib(tmp_path, 'beat_iso=2026-09-25T00:00:00Z; tuning_report "" 0')
    lines = out.splitlines()
    epoch, stamp = lines[0].split()
    assert epoch.isdigit() and stamp == "2026-09-25T00:00:00Z"
    names = [line.split()[0] for line in lines[1:]]
    assert "net.netfilter.nf_conntrack_tcp_be_liberal" in names
    assert "net.netfilter.nf_conntrack_checksum" in names
    assert all(len(line.split()) == 4 and line.split()[3] in ("ok", "BAD") for line in lines[1:])


def test_poller_writes_the_report_next_to_its_heartbeat():
    script = SCRIPT.read_text(encoding="utf-8")
    assert '"$STATE_DIR/tuning.tmp"' in script and 'mv -f "$STATE_DIR/tuning.tmp" "$STATE_DIR/tuning"' in script
    assert "sudo" not in script


def test_the_poller_expects_what_the_boot_configuration_sets():
    """The values the poller checks must be the ones the sysctl drop-in and the tuning script apply."""
    script = SCRIPT.read_text(encoding="utf-8")
    dropin = (REPO / "conntrack-tuning" / "99-optigate-conntrack.conf").read_text(encoding="utf-8")
    tuning = (REPO / "nic-tuning" / "optigate-nic-tuning.sh").read_text(encoding="utf-8")
    assert '"net.netfilter.nf_conntrack_tcp_be_liberal=1"' in script
    assert '"net.netfilter.nf_conntrack_checksum=0"' in script
    assert "net.netfilter.nf_conntrack_tcp_be_liberal = 1" in dropin
    assert "net.netfilter.nf_conntrack_checksum = 0" in dropin
    for expected in ('"net.core.netdev_max_backlog=5000"', '"net.core.rps_sock_flow_entries=32768"',
                     '"net.ipv4.conf.all.route_localnet=1"'):
        assert expected in script
    assert "netdev_max_backlog=5000" in tuning and "rfs_total_entries=32768" in tuning
    assert "rx-usecs 50 rx-frames 8" in tuning
    assert "gro off gso off tso off" in tuning


def test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports():
    """The dashboard image copies its modules by name. On 2026-09-25 host_tuning_status.py was imported
    but not copied, and the dashboard container crash-looped with ModuleNotFoundError on the box."""
    import re
    dockerfile = (REPO / "dashboard" / "Dockerfile").read_text(encoding="utf-8")
    copied = set(re.findall(r"dashboard/([A-Za-z_]+)\.py", " ".join(l for l in dockerfile.splitlines() if l.startswith("COPY dashboard/"))))
    imported = set(re.findall(r"^import ([A-Za-z_]+)$", (REPO / "dashboard" / "dashboard.py").read_text(encoding="utf-8"), flags=re.M))
    local = {p.stem for p in (REPO / "dashboard").glob("*.py")}
    missing = sorted((imported & local) - copied)
    assert missing == [], f"imported by dashboard.py but not COPY'd in dashboard/Dockerfile: {missing}"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_poller_checks_cpufreq_across_all_cores(tmp_path):
    for i, gov in enumerate(("performance", "performance", "powersave")):
        d = tmp_path / f"cpu{i}" / "cpufreq"
        d.mkdir(parents=True)
        (d / "scaling_governor").write_text(gov + "\n")
    script = SCRIPT.read_text(encoding="utf-8")
    assert '"cpufreq.$key" "performance"' in script
    # run the real helper against a fake sysfs tree by rewriting its glob
    fn = script[script.index("read_cpufreq() {"):script.index("# `ethtool -k` on stdin")]
    fn = fn.replace("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/", tmp_path.as_posix() + "/cpu[0-9]*/cpufreq/")
    cmd = fn + 'read_cpufreq scaling_governor; echo "$REPLY"; read_cpufreq nothing; echo "$REPLY"'
    out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout.split()
    assert out == ["mixed", "?"]
    (tmp_path / "cpu2" / "cpufreq" / "scaling_governor").write_text("performance\n")
    out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout.split()
    assert out == ["performance", "?"]
