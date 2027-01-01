"""nic-tuning/optigate-nic-tuning.sh: the boot-time NIC tuning the production box relies on."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "nic-tuning" / "optigate-nic-tuning.sh"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_script_is_valid_bash():
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True)
    assert result.returncode == 0, result.stderr


def test_script_applies_every_documented_setting():
    script = SCRIPT.read_text(encoding="utf-8")
    for needle in (
        "rps_cpus", "rps_flow_cnt", "net.core.netdev_max_backlog=5000", "route_localnet=1",
        "ethtool -C \"$iface\" rx-usecs 50 rx-frames 8",
        "ethtool -K \"$iface\" gro off gso off tso off",
        "ethtool --set-eee \"$iface\" eee off",
    ):
        assert needle in script


def test_script_leaves_pause_frames_alone():
    """Pause off was tried on 2026-09-25 and did not stop the stalls (it only turned
    them into steady rx_missed loss), so the boot script must not change flow control."""
    assert "ethtool -A" not in SCRIPT.read_text(encoding="utf-8")


def test_script_reapplies_the_conntrack_sysctls_after_loading_the_module():
    """2026-09-25: the sysctl.d drop-in was intact but tcp_be_liberal/checksum were not in effect after a
    power-cycle (sysctl ran before nf_conntrack was loaded). The tuning script is the second line of defence."""
    script = SCRIPT.read_text(encoding="utf-8")
    # The module itself is loaded at boot by modules-load.d and at install by
    # setup.sh; the unit has no CAP_SYS_MODULE (internal #34).
    assert "modprobe" not in script.split("apply_conntrack_sysctls() {", 1)[1].split("\n}", 1)[0]
    assert "net.netfilter.nf_conntrack_tcp_be_liberal=1" in script
    assert "net.netfilter.nf_conntrack_checksum=0" in script
    # applied before the interface auto-detection, which can exit early
    assert script.rindex("apply_conntrack_sysctls") < script.index("could not auto-detect")


def test_the_module_is_loaded_early_and_setup_installs_it():
    repo = SCRIPT.parent.parent
    conf = (repo / "conntrack-tuning" / "modules-load" / "optigate-nf_conntrack.conf").read_text(encoding="utf-8")
    assert "nf_conntrack" in [line.strip() for line in conf.splitlines() if not line.startswith("#")]
    setup = (repo / "setup.sh").read_text(encoding="utf-8")
    assert "/etc/modules-load.d/optigate-nf_conntrack.conf" in setup
    # the sysctl drop-in must still hold the two values
    dropin = (repo / "conntrack-tuning" / "99-optigate-conntrack.conf").read_text(encoding="utf-8")
    assert "net.netfilter.nf_conntrack_tcp_be_liberal = 1" in dropin
    assert "net.netfilter.nf_conntrack_checksum = 0" in dropin


def test_script_pins_the_cpu_frequency_policy_to_performance():
    """Owner's direction 2026-09-26: governor and EPP are performance on every core, at every boot."""
    script = SCRIPT.read_text(encoding="utf-8")
    assert "scaling_governor=performance" in script and "energy_performance_preference=performance" in script
    assert "cpu[0-9]*/cpufreq" in script


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("state, warns", [
    ("enabled", True), ("disabled", True), ("static", True),
    ("masked", False), ("masked-runtime", False), ("not-found", False), ("", False),
])
def test_script_names_power_profiles_daemon_unless_it_cannot_start(state, warns):
    """power-profiles-daemon put the CPU policy back to balanced after every reboot
    (2026-11-05). Disabled still counts: D-Bus can start it on demand."""
    script = SCRIPT.read_text(encoding="utf-8")
    func = re.search(r"^warn_power_profiles_daemon\(\) \{\n.*?^\}\n", script, re.M | re.S).group(0)
    fakes = ('log() { echo "$*"; }\n'
             'systemctl() { [ -n "$FAKE_STATE" ] && echo "$FAKE_STATE"; return 1; }\n')
    result = subprocess.run(["bash", "-c", fakes + func + "warn_power_profiles_daemon"],
                            capture_output=True, text=True, env={**os.environ, "FAKE_STATE": state})
    assert result.returncode == 0, result.stderr
    if warns:
        assert f"power-profiles-daemon is {state}" in result.stdout
        assert "sudo systemctl mask --now power-profiles-daemon.service" in result.stdout
    else:
        assert result.stdout == ""


UNIT =(SCRIPT.parent / "optigate-nic-tuning.service").read_text(encoding="utf-8")


def _unit_values(key):
    return [line.split("=", 1)[1] for line in UNIT.splitlines() if line.startswith(key + "=")]


def test_unit_keeps_only_the_capability_it_needs():
    """internal #34: root (it writes root-owned /proc/sys and /sys files) but only
    CAP_NET_ADMIN, which the rps_cpus and ethtool writes check."""
    assert _unit_values("CapabilityBoundingSet") == ["CAP_NET_ADMIN"]
    for needle in ("NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectKernelModules=yes",
                   "SystemCallFilter=@system-service", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK"):
        assert needle in UNIT


def test_unit_can_still_write_kernel_tunables():
    """ProtectKernelTunables would make /proc/sys and /sys read-only -- the very
    files this unit exists to write."""
    assert not any(line.startswith("ProtectKernelTunables") for line in UNIT.splitlines())


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("cores, mask", [
    (1, "1"), (4, "f"), (32, "ffffffff"), (33, "1,ffffffff"), (63, "7fffffff,ffffffff"),
    (64, "ffffffff,ffffffff"), (70, "3f,ffffffff,ffffffff"),
])
def test_the_rps_mask_covers_every_core(cores, mask):
    """internal #463: one 64-bit shift overflowed at 63 cores."""
    script = SCRIPT.read_text(encoding="utf-8")
    func = re.search(r"^rps_mask\(\) \{\n.*?^\}\n", script, re.M | re.S).group(0)
    result = subprocess.run(["bash", "-c", func + f"rps_mask {cores}"], capture_output=True, text=True)
    assert result.stdout.strip() == mask, result.stderr
