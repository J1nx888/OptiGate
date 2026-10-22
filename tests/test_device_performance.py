"""Device performance (internal #35): the poller's `device` report, the dashboard's
reading of it, and its warning events."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import device_performance as dp

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "diagnostic-poller" / "optigate-diagnostic-poller.sh"
NOW = 1_800_000_000.0

# From the production Beelink (Intel N100), 2026-09-28, with its own header.
BEELINK = "\n".join([
    f"{int(NOW) - 5} 2027-01-15T08:00:00Z",
    "uptime\t271349",
    "load\t0.22\t0.40\t0.35",
    "cpu\t4\t5.7\t0.3",
    "mem\t15620128\t13287908\t4194300\t4194300",
    "temp\tacpitz\t\t27800\t\t\t0",
    "temp\tnvme\tComposite\t33850\t89850\t94850\t0",
    "temp\tnvme\tSensor 1\t33850\t65261850\t\t0",
    "temp\tnvme\tSensor 2\t39850\t65261850\t\t0",
    "temp\tcoretemp\tPackage id 0\t40000\t105000\t105000\t0",
    "temp\tcoretemp\tCore 0\t39000\t105000\t105000\t0",
    "temp\tcoretemp\tCore 3\t41000\t105000\t105000\t0",
    "disk\t/\t490048472\t29083220\t435998648",
    "nic\tenp1s0\tup\t1000\tfull\t15108264\t15126153\t1651\t1679",
    "throttle\t0\t0",
    "edac\t0\t0",
    "nvme\tnvme0\tlive\t512GB SSD",
]) + "\n"


def _report(tmp_path, text=BEELINK, **replace):
    for old, new in replace.items():
        text = text.replace(old.replace("__", "\t"), new.replace("__", "\t"))
    path = tmp_path / "device"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_beelink_report_is_healthy(tmp_path):
    current = dp.status(_report(tmp_path), now=NOW)
    assert current["state"] == "ok" and current["warnings"] == [] and current["age_seconds"] == 5
    report = current["report"]
    assert report["cpu"] == {"cores": 4, "busy": 5.7, "softirq": 0.3}
    assert report["disks"][0]["used_percent"] == 6.3
    assert report["mem"]["swap_used_percent"] == 0.0


def test_sensor_limits_use_max_then_crit_and_ignore_placeholders(tmp_path):
    temps = {(t["chip"], t["label"]): t["limit"] for t in dp.status(_report(tmp_path), now=NOW)["report"]["temps"]}
    assert temps[("nvme", "Composite")] == 89.85
    assert temps[("nvme", "Sensor 1")] is None  # 65261.85 C is a placeholder
    assert temps[("coretemp", "Package id 0")] == 105.0
    assert temps[("acpitz", "")] is None


def test_the_card_shows_one_telling_reading_per_chip(tmp_path):
    """The NVMe drive's Composite (rated against its limit) beats its hotter
    but limitless raw sensors; among readings with a limit, the closest to it."""
    temps = dp.status(_report(tmp_path), now=NOW)["temps"]
    assert [(t["chip"], t["label"], t["celsius"], t["limit"]) for t in temps] == [
        ("acpitz", "", 27.8, None), ("coretemp", "Core 3", 41.0, 105.0), ("nvme", "Composite", 33.9, 89.85)]


def test_a_hot_raw_sensor_still_flags_its_chip(tmp_path):
    """Only the displayed reading changes: a raw sensor near a real limit still warns."""
    temps = dp.status(_report(tmp_path, **{"Sensor 1__33850__65261850__": "Sensor 1__33850__40000__"}), now=NOW)["temps"]
    nvme = next(t for t in temps if t["chip"] == "nvme")
    assert nvme["warn"] is True


@pytest.mark.parametrize("replace, key, critical", [
    ({"Composite__33850": "Composite__81000"}, "temp:nvme Composite", False),
    ({"Composite__33850": "Composite__91000"}, "temp:nvme Composite", True),
    ({"Package id 0__40000__105000__105000__0": "Package id 0__40000__105000__105000__1"}, "temp:coretemp Package id 0", True),
    ({"29083220__435998648": "440000000__40000000"}, "disk:/", False),
    ({"13287908": "1000000"}, "mem", False),
    ({"4194300__4194300": "4194300__1000000"}, "swap", False),
    ({"enp1s0__up": "enp1s0__down"}, "nic:down", True),
    ({"up__1000__full": "up__100__full"}, "nic:slow", False),
    ({"1000__full": "1000__half"}, "nic:slow", False),
    ({"edac__0__0": "edac__0__2"}, "edac:ue", True),
    ({"edac__0__0": "edac__3__0"}, "edac:ce", False),
    ({"nvme0__live": "nvme0__dead"}, "nvme:nvme0", True),
])
def test_each_problem_is_a_warning(tmp_path, replace, key, critical):
    current = dp.status(_report(tmp_path, **replace), now=NOW)
    assert current["state"] == "warning"
    assert [(w["key"], w["critical"]) for w in current["warnings"]] == [(key, critical)]


def test_stale_missing_and_garbled_reports(tmp_path):
    assert dp.status(_report(tmp_path), now=NOW + dp.STALE_AFTER_SECONDS + 10)["state"] == "stale"
    assert dp.status(tmp_path / "nope", now=NOW)["state"] == "not_installed"
    assert dp.status(_report(tmp_path, text="garbage\n"), now=NOW)["state"] == "stale"


def test_rows_read_like_the_card(tmp_path):
    rows = {r["what"] + ": " + r["value"] for r in dp.rows(dp.status(_report(tmp_path), now=NOW))}
    for expected in (
        "CPU: 4 cores, 5.7% busy (0.3% handling network traffic), load 0.22 / 0.4 / 0.35",
        "Memory: 12.7 GB of 14.9 GB available; swap 0% used",
        "Temperature: coretemp Core 3: 41 °C (limit 105 °C)",
        "Disk: /: 6.3% used of 467.3 GB",
        "Network: enp1s0 up, 1000 Mb/s full duplex; in 15.1 Mb/s, out 15.1 Mb/s",
        "Drive: nvme0 (512GB SSD): live",
        "Heat throttling: none since boot",
        "Memory errors: 0 corrected, 0 uncorrected since boot",
        "Uptime: 3 d 3 h",
    ):
        assert expected in rows, (expected, rows)


def _events(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'device_health' ORDER BY id")]


def test_one_event_when_a_warning_starts_and_one_when_it_clears(conn, tmp_path):
    hot = _report(tmp_path, **{"Composite__33850": "Composite__91000"})
    state = dp.check_once(conn, None, hot, now=NOW)
    state = dp.check_once(conn, state, hot, now=NOW)
    cool = _report(tmp_path)
    state = dp.check_once(conn, state, cool, now=NOW)
    events = _events(conn)
    assert len(events) == 2
    assert events[0][0] == "error" and "nvme Composite is at 91 °C" in events[0][1]
    assert events[1][0] == "recovery" and events[1][1].startswith("Cleared: nvme Composite")


def test_a_stale_report_keeps_a_warning_open(conn, tmp_path):
    hot = _report(tmp_path, **{"Composite__33850": "Composite__91000"})
    state = dp.check_once(conn, None, hot, now=NOW)
    state = dp.check_once(conn, state, hot, now=NOW + 3600)  # stale
    state = dp.check_once(conn, state, hot, now=NOW)
    assert len(_events(conn)) == 1


def test_throttling_is_reported_when_it_goes_up_not_at_start(conn, tmp_path):
    state = dp.check_once(conn, None, _report(tmp_path, **{"throttle__0__0": "throttle__5__1"}), now=NOW)
    assert _events(conn) == []  # since-boot counts at startup are history, not news
    state = dp.check_once(conn, state, _report(tmp_path, **{"throttle__0__0": "throttle__9__1"}), now=NOW)
    assert _events(conn) == [("info", "The CPU throttled itself for heat 4 more time(s) (core 9, package 1 since boot)")]


# ---- the poller side ----

def _fixture_tree(tmp_path) -> Path:
    root = tmp_path / "host"
    files = {
        "proc/uptime": "271349.46 1046578.84\n",
        "proc/loadavg": "0.22 0.40 0.35 1/400 1234\n",
        "proc/stat": "cpu  1000 0 500 8000 100 0 50 0 0 0\ncpu0 1 1 1 1 1 1 1 1 0 0\ncpu1 1 1 1 1 1 1 1 1 0 0\nintr 1\n",
        "proc/meminfo": "MemTotal:       16000000 kB\nMemFree: 1 kB\nMemAvailable:   12000000 kB\nSwapTotal: 4000000 kB\nSwapFree: 4000000 kB\n",
        "sys/class/hwmon/hwmon0/name": "coretemp\n",
        "sys/class/hwmon/hwmon0/temp1_input": "53000\n",
        "sys/class/hwmon/hwmon0/temp1_label": "Package id 0\n",
        "sys/class/hwmon/hwmon0/temp1_max": "105000\n",
        "sys/class/hwmon/hwmon0/temp1_crit": "105000\n",
        "sys/class/hwmon/hwmon0/temp1_crit_alarm": "0\n",
        "sys/class/net/eth9/operstate": "up\n",
        "sys/class/net/eth9/speed": "1000\n",
        "sys/class/net/eth9/duplex": "full\n",
        "sys/class/net/eth9/statistics/rx_bytes": "1000\n",
        "sys/class/net/eth9/statistics/tx_bytes": "2000\n",
        "sys/class/net/eth9/statistics/rx_packets": "10\n",
        "sys/class/net/eth9/statistics/tx_packets": "20\n",
        "sys/devices/system/cpu/cpu0/thermal_throttle/core_throttle_count": "2\n",
        "sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count": "1\n",
        "sys/devices/system/cpu/cpu1/thermal_throttle/core_throttle_count": "3\n",
        "sys/devices/system/cpu/cpu1/thermal_throttle/package_throttle_count": "1\n",
        "sys/devices/system/edac/mc/mc0/ce_count": "0\n",
        "sys/devices/system/edac/mc/mc0/ue_count": "0\n",
        "sys/class/nvme/nvme0/state": "live\n",
        "sys/class/nvme/nvme0/model": "512GB SSD            \n",
    }
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))  # Unix line endings, like the real /proc and /sys
    return root


def _run_device(tmp_path, body: str) -> str:
    root = _fixture_tree(tmp_path)
    cmd = (
        f'export OG_DIAG_LIB=1 OG_DIAG_LOG_DIR="{(tmp_path / "log").as_posix()}" '
        f'OG_DIAG_STATE_DIR="{(tmp_path / "state").as_posix()}" '
        f'DEV_SYS="{(root / "sys").as_posix()}" DEV_PROC="{(root / "proc").as_posix()}"; '
        f'source "{SCRIPT.as_posix()}"; '
        "device_disks() { printf '/\\t1000\\t950\\t50\\n'; }; " + body
    )
    result = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_device_report_reads_every_source(tmp_path):
    out = _run_device(tmp_path, "device_report eth9").splitlines()
    assert "uptime\t271349" in out
    assert "load\t0.22\t0.40\t0.35" in out
    assert "cpu\t2\t?\t?" in out  # no rate before a second sample
    assert "mem\t16000000\t12000000\t4000000\t4000000" in out
    assert "temp\tcoretemp\tPackage id 0\t53000\t105000\t105000\t0" in out
    assert "disk\t/\t1000\t950\t50" in out
    assert "nic\teth9\tup\t1000\tfull\t?\t?\t?\t?" in out
    assert "throttle\t5\t1" in out
    assert "edac\t0\t0" in out
    assert "nvme\tnvme0\tlive\t512GB SSD" in out
    report = dp.parse("\n".join(out))
    assert report is not None and dp.warnings(report) == [{"key": "disk:/", "critical": False,
                                                           "message": "Disk / is 95% full"}]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_device_report_computes_rates_from_the_previous_sample(tmp_path):
    body = (
        "device_report eth9 >/dev/null; "
        f'printf "cpu  1600 0 700 9600 100 0 150 0 0 0\\ncpu0 1\\nintr 1\\n" > "$DEV_PROC/stat"; '
        'echo 1001000 > "$DEV_SYS/class/net/eth9/statistics/rx_bytes"; '
        "device_report eth9"
    )
    out = _run_device(tmp_path, body).splitlines()
    cpu = next(line for line in out if line.startswith("cpu\t")).split("\t")
    # 2500 jiffies passed, 1600 idle -> 36% busy; 100 softirq -> 4%.
    assert cpu[2:] == ["36.0", "4.0"]
    nic = next(line for line in out if line.startswith("nic\t")).split("\t")
    assert int(nic[5]) > 0 and nic[6] == "0"


def test_poller_writes_the_device_report_with_the_heartbeat():
    script = SCRIPT.read_text(encoding="utf-8")
    beat = script[script.index("if [ $((n % HEARTBEAT_EVERY)) -eq 0 ]"):script.index("if [ $((n % CONNTRACK_EVERY)) -eq 0 ]")]
    assert 'device_report "$iface" > "$STATE_DIR/device.tmp"' in beat
    assert 'mv -f "$STATE_DIR/device.tmp" "$STATE_DIR/device"' in beat
