"""The box's own health for the Health page (internal #35): temperatures, CPU and
memory load, disks, the NIC's link and throughput, CPU thermal throttling,
memory errors (EDAC) and the NVMe drive's state.

The host diagnostic poller (diagnostic-poller/) writes it every 10 seconds
as `device` next to its heartbeat -- see that script's "device performance"
section for the line format. It reads only what needs no privileges, so
full SMART data (NVMe wear, media errors) isn't included. docker-compose.yml
bind-mounts the directory read-only at /diagnostics; the dashboard never
gets host access of its own.

status() turns the file into the card; check_once() records ONE
system_events row when a warning appears and one when it clears, per
warning (same shape as host_tuning_status.py), plus one whenever the CPU
throttle count goes up."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import db
import system_events

log = logging.getLogger("device_performance")

DEVICE_PATH = Path(os.environ.get("OG_DIAGNOSTICS_DIR", "/diagnostics")) / "device"
STALE_AFTER_SECONDS = 60  # six missed 10-second updates
DEFAULT_INTERVAL_SECONDS = 60.0
EVENT_SOURCE = "device_health"

TEMP_WARN_MARGIN_C = 10     # warn this close to a sensor's own limit
TEMP_LIMIT_SANE_MAX_C = 150  # some sensors report a placeholder limit (e.g. 65261.85 C)
DISK_WARN_PERCENT = 90
MEM_WARN_AVAILABLE_PERCENT = 10
SWAP_WARN_USED_PERCENT = 50


def _num(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: str) -> int | None:
    number = _num(value)
    return None if number is None else int(number)


def _percent(part: float | None, whole: float | None) -> float | None:
    if part is None or not whole:
        return None
    return round(100.0 * part / whole, 1)


def parse(text: str) -> dict | None:
    """The report as a dict, or None if its header is missing or garbled."""
    lines = text.splitlines()
    try:
        header = lines[0].split()
        written = float(header[0])
    except (IndexError, ValueError):
        return None
    report: dict = {
        "written": written, "checked_at": header[1] if len(header) > 1 else None,
        "uptime_s": None, "load": None, "cpu": None, "mem": None, "temps": [], "disks": [],
        "nic": None, "throttle": None, "edac": None, "nvme": [],
    }
    for line in lines[1:]:
        f = line.split("\t")
        kind = f[0]
        if kind == "uptime" and len(f) >= 2:
            report["uptime_s"] = _int(f[1])
        elif kind == "load" and len(f) >= 4:
            report["load"] = [_num(v) for v in f[1:4]]
        elif kind == "cpu" and len(f) >= 4:
            report["cpu"] = {"cores": _int(f[1]), "busy": _num(f[2]), "softirq": _num(f[3])}
        elif kind == "mem" and len(f) >= 5:
            total, avail, swap_total, swap_free = (_num(v) for v in f[1:5])
            report["mem"] = {
                "total_kb": total, "available_kb": avail,
                "available_percent": _percent(avail, total),
                "swap_total_kb": swap_total,
                "swap_used_percent": _percent((swap_total or 0) - (swap_free or 0), swap_total)
                if swap_total and swap_free is not None else None,
            }
        elif kind == "temp" and len(f) >= 7:
            current = _num(f[3])
            if current is None:
                continue
            limit = None
            for candidate in (_num(f[4]), _num(f[5])):  # the sensor's max, else its crit
                if candidate and 0 < candidate / 1000 <= TEMP_LIMIT_SANE_MAX_C:
                    limit = candidate / 1000
                    break
            report["temps"].append({
                "chip": f[1], "label": f[2], "celsius": round(current / 1000, 1),
                "limit": limit, "alarm": f[6].strip() == "1",
            })
        elif kind == "disk" and len(f) >= 5:
            size, used, avail = (_num(v) for v in f[2:5])
            report["disks"].append({
                "mount": f[1], "size_kb": size, "used_kb": used, "avail_kb": avail,
                # df's own "Capacity": used / (used + available), not used / size.
                "used_percent": _percent(used, (used or 0) + (avail or 0)),
            })
        elif kind == "nic" and len(f) >= 9:
            report["nic"] = {
                "iface": f[1], "operstate": f[2], "speed": _int(f[3]), "duplex": f[4],
                "rx_bps": _num(f[5]), "tx_bps": _num(f[6]), "rx_pps": _num(f[7]), "tx_pps": _num(f[8]),
            }
        elif kind == "throttle" and len(f) >= 3:
            report["throttle"] = {"core": _int(f[1]), "package": _int(f[2])}
        elif kind == "edac" and len(f) >= 3:
            report["edac"] = {"corrected": _int(f[1]), "uncorrected": _int(f[2])}
        elif kind == "nvme" and len(f) >= 4:
            report["nvme"].append({"name": f[1], "state": f[2], "model": f[3].strip()})
    return report


def warnings(report: dict) -> list[dict]:
    """Every current problem as {"key", "message", "critical"}; `key` is
    stable while the problem lasts, so events fire once per incident."""
    out = []
    for t in report["temps"]:
        name = f"{t['chip']} {t['label']}".strip()
        if t["alarm"]:
            out.append({"key": f"temp:{name}", "critical": True,
                        "message": f"{name} is signalling a temperature alarm ({t['celsius']:g} °C)"})
        elif t["limit"] is not None and t["celsius"] >= t["limit"] - TEMP_WARN_MARGIN_C:
            out.append({"key": f"temp:{name}", "critical": t["celsius"] >= t["limit"],
                        "message": f"{name} is at {t['celsius']:g} °C, near its {t['limit']:g} °C limit"})
    for d in report["disks"]:
        if d["used_percent"] is not None and d["used_percent"] >= DISK_WARN_PERCENT:
            out.append({"key": f"disk:{d['mount']}", "critical": d["used_percent"] >= 98,
                        "message": f"Disk {d['mount']} is {d['used_percent']:g}% full"})
    mem = report["mem"]
    if mem and mem["available_percent"] is not None and mem["available_percent"] < MEM_WARN_AVAILABLE_PERCENT:
        out.append({"key": "mem", "critical": False,
                    "message": f"Only {mem['available_percent']:g}% of memory is available"})
    if mem and mem["swap_used_percent"] is not None and mem["swap_used_percent"] >= SWAP_WARN_USED_PERCENT:
        out.append({"key": "swap", "critical": False, "message": f"Swap is {mem['swap_used_percent']:g}% used"})
    nic = report["nic"]
    if nic:
        if nic["operstate"] != "up":
            out.append({"key": "nic:down", "critical": True,
                        "message": f"Network link {nic['iface']} is {nic['operstate']}"})
        elif nic["duplex"] == "half" or (nic["speed"] is not None and 0 < nic["speed"] <= 100):
            out.append({"key": "nic:slow", "critical": False,
                        "message": f"Network link {nic['iface']} came up at {nic['speed']} Mb/s {nic['duplex']} duplex "
                                   "-- usually a cable or port problem"})
    edac = report["edac"]
    if edac and edac["uncorrected"]:
        out.append({"key": "edac:ue", "critical": True,
                    "message": f"{edac['uncorrected']} uncorrected memory error(s) since boot -- the RAM may be failing"})
    elif edac and edac["corrected"]:
        out.append({"key": "edac:ce", "critical": False,
                    "message": f"{edac['corrected']} corrected memory error(s) since boot"})
    for drive in report["nvme"]:
        if drive["state"] != "live":
            out.append({"key": f"nvme:{drive['name']}", "critical": True,
                        "message": f"Drive {drive['name']} ({drive['model']}) is in state '{drive['state']}'"})
    return out


def _rank(t: dict) -> tuple:
    """How a chip's reading ranks for display: one with a limit beats one
    without (an NVMe drive's "Composite" is what it rates against its
    limit; its raw "Sensor N" readings have none), then the closest to its
    limit, then the hottest."""
    if t["limit"]:
        return (1, t["celsius"] / t["limit"], t["celsius"])
    return (0, 0.0, t["celsius"])


def _hottest_per_chip(temps: list[dict]) -> list[dict]:
    """One row per sensor chip -- its most telling reading (see _rank),
    flagged if any of the chip's readings is near its limit or alarming."""
    by_chip: dict[str, dict] = {}
    for t in temps:
        near = t["alarm"] or (t["limit"] is not None and t["celsius"] >= t["limit"] - TEMP_WARN_MARGIN_C)
        row = by_chip.get(t["chip"])
        if row is None or _rank(t) > _rank(row):
            by_chip[t["chip"]] = {**t, "warn": near or bool(row and row["warn"])}
        elif near:
            row["warn"] = True
    return sorted(by_chip.values(), key=lambda r: r["chip"])


def status(path: Path | None = None, now: float | None = None) -> dict:
    """{"state": "ok" | "warning" | "stale" | "not_installed", "report", "warnings",
    "temps" (hottest per chip), "age_seconds"}. An unreadable or garbled file is stale."""
    now = time.time() if now is None else now
    path = DEVICE_PATH if path is None else path
    empty = {"report": None, "warnings": [], "temps": [], "age_seconds": None}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"state": "not_installed", **empty}
    except OSError:
        return {"state": "stale", **empty}
    report = parse(text)
    if report is None:
        return {"state": "stale", **empty}
    age = max(0.0, now - report["written"])
    found = warnings(report)
    if age > STALE_AFTER_SECONDS:
        state = "stale"
    else:
        state = "warning" if found else "ok"
    return {"state": state, "report": report, "warnings": found,
            "temps": _hottest_per_chip(report["temps"]), "age_seconds": int(age)}


def _rate(bps: float | None) -> str:
    if bps is None:
        return "?"
    for unit, size in (("Gb/s", 1e9), ("Mb/s", 1e6), ("kb/s", 1e3)):
        if bps >= size:
            return f"{bps / size:.1f} {unit}"
    return f"{bps:.0f} b/s"


def _size(kb: float | None) -> str:
    if kb is None:
        return "?"
    gb = kb / (1024 * 1024)
    return f"{gb:.1f} GB" if gb >= 1 else f"{kb / 1024:.0f} MB"


def _duration(seconds: int | None) -> str:
    if seconds is None:
        return "?"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    return f"{days} d {hours} h" if days else f"{hours} h {rest // 60} min"


def rows(current: dict) -> list[dict]:
    """The Health card's table: [{"what", "value", "warn"}]."""
    report = current.get("report")
    if not report:
        return []
    warned = {w["key"] for w in current["warnings"]}
    out = []
    cpu, load = report["cpu"], report["load"]
    if cpu:
        busy = "measuring" if cpu["busy"] is None else f"{cpu['busy']:g}% busy"
        soft = "" if cpu["softirq"] is None else f" ({cpu['softirq']:g}% handling network traffic)"
        loadtxt = "" if not load else f", load {' / '.join(f'{v:g}' for v in load if v is not None)}"
        out.append({"what": "CPU", "value": f"{cpu['cores']} cores, {busy}{soft}{loadtxt}", "warn": False})
    mem = report["mem"]
    if mem:
        value = f"{_size(mem['available_kb'])} of {_size(mem['total_kb'])} available"
        if mem["swap_used_percent"] is not None:
            value += f"; swap {mem['swap_used_percent']:g}% used"
        out.append({"what": "Memory", "value": value, "warn": bool({"mem", "swap"} & warned)})
    for t in current["temps"]:
        limit = f" (limit {t['limit']:g} °C)" if t["limit"] is not None else ""
        label = f" {t['label']}" if t["label"] else ""
        out.append({"what": "Temperature", "value": f"{t['chip']}{label}: {t['celsius']:g} °C{limit}",
                    "warn": t["warn"]})
    for d in report["disks"]:
        out.append({"what": "Disk", "value": f"{d['mount']}: {d['used_percent']:g}% used of {_size(d['size_kb'])}",
                    "warn": f"disk:{d['mount']}" in warned})
    nic = report["nic"]
    if nic:
        link = f"{nic['iface']} {nic['operstate']}, {nic['speed']} Mb/s {nic['duplex']} duplex"
        traffic = (f"; in {_rate(nic['rx_bps'])}, out {_rate(nic['tx_bps'])}"
                   if nic["rx_bps"] is not None else "; measuring")
        out.append({"what": "Network", "value": link + traffic, "warn": bool({"nic:down", "nic:slow"} & warned)})
    for drive in report["nvme"]:
        out.append({"what": "Drive", "value": f"{drive['name']} ({drive['model']}): {drive['state']}",
                    "warn": f"nvme:{drive['name']}" in warned})
    throttle = report["throttle"]
    if throttle:
        total = (throttle["core"] or 0) + (throttle["package"] or 0)
        out.append({"what": "Heat throttling", "value": "none since boot" if not total
                    else f"{total} time(s) since boot (core {throttle['core']}, package {throttle['package']})",
                    "warn": False})
    edac = report["edac"]
    if edac:
        out.append({"what": "Memory errors", "value": f"{edac['corrected']} corrected, {edac['uncorrected']} uncorrected since boot",
                    "warn": bool({"edac:ue", "edac:ce"} & warned)})
    out.append({"what": "Uptime", "value": _duration(report["uptime_s"]), "warn": False})
    return out


def check_once(conn, previous: dict | None, path: Path | None = None, now: float | None = None) -> dict:
    """Logs an event for each warning that just appeared or cleared, and for
    a rise in the CPU throttle count; returns the state for the next call.
    A stale or missing report changes nothing (the poller card reports that),
    so open warnings stay open across it. The first check after the dashboard
    starts counts existing warnings as new."""
    previous = previous or {"active": {}, "throttle": None}
    current = status(path, now)
    if current["state"] in ("stale", "not_installed"):
        return previous
    active = {w["key"]: w for w in current["warnings"]}
    for key, w in active.items():
        if key not in previous["active"]:
            system_events.log_event(conn, EVENT_SOURCE, "error" if w["critical"] else "info", w["message"])
    for key, w in previous["active"].items():
        if key not in active:
            system_events.log_event(conn, EVENT_SOURCE, "recovery", f"Cleared: {w['message']}")
    throttle = current["report"]["throttle"]
    total = None if throttle is None else (throttle["core"] or 0) + (throttle["package"] or 0)
    if total is not None and previous["throttle"] is not None and total > previous["throttle"]:
        system_events.log_event(
            conn, EVENT_SOURCE, "info",
            f"The CPU throttled itself for heat {total - previous['throttle']} more time(s) "
            f"(core {throttle['core']}, package {throttle['package']} since boot)",
        )
    return {"active": active, "throttle": total if total is not None else previous["throttle"]}


def start(
    path: Path | None = None,
    interval: float = DEFAULT_INTERVAL_SECONDS,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    """Runs check_once() every `interval` seconds on a daemon thread with its own
    DB connection. A failed check is logged and retried next cycle."""
    stop = stop_event or threading.Event()

    def _loop() -> None:
        conn = None
        state = None
        try:
            while True:
                try:
                    if conn is None:
                        conn = db.get_conn()
                    state = check_once(conn, state, path)
                except Exception:
                    log.exception("device health check failed -- retrying next cycle")
                if stop.wait(interval):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="device-performance", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread
