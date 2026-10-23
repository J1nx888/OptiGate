"""The SPA's diagnostic-message lookup table (spa/src/i18n/diagnosticPatterns.json)
must recognise every message shape the dashboard-side producers write
(the internal planning notes §5d, owner decision Q3). A producer whose wording changes, or
a new message shape, fails here until the table and health.json are
updated. Messages written by other processes (controller/Go fail reasons,
relay errors) can't be generated here; unknown ones are shown verbatim by
design."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import device_performance
import host_tuning_status
import ipv6_watch

REPO = Path(__file__).resolve().parent.parent
PATTERNS = json.loads((REPO / "spa" / "src" / "i18n" / "diagnosticPatterns.json").read_text(encoding="utf-8"))
HEALTH_JSON = json.loads((REPO / "spa" / "src" / "i18n" / "locales" / "en" / "health.json").read_text(encoding="utf-8"))
COMPILED = [(p["id"], p["source"], re.compile(p["pattern"].replace("(?<", "(?P<"))) for p in PATTERNS]


def _first_match(message: str):
    for pid, source, rx in COMPILED:
        m = rx.fullmatch(message)
        if m:
            return pid, source, m
    return None


def _device_report(lines: list[str]) -> dict:
    return device_performance.parse("\n".join([f"{time.time()} 2026-09-29T14:00:00Z", *lines]))


REPORT_MANY_WARNINGS = _device_report([
    "uptime\t90000",
    "load\t0.52\t0.4\t0.31",
    "cpu\t4\t7.5\t1.2",
    "mem\t8000000\t400000\t2000000\t800000",
    "temp\tacpitz\ttemp1\t95500\t100000\t0\t0",
    "temp\tcoretemp\tPackage id 0\t80000\t90000\t100000\t1",
    "temp\tnvme\t\t40000\t\t\t0",
    "disk\t/\t100000000\t95000000\t5000000",
    "nic\tenp1s0\tup\t100\thalf\t1500000\t2500\t10\t20",
    "throttle\t2\t1",
    "edac\t0\t1",
    "nvme\tnvme0\tresetting\tSamsung SSD 980",
])
REPORT_OTHER = _device_report([
    "uptime\t3700",
    "load\t0.1\t0.1\t0.1",
    "cpu\t4\t-\t-",
    "mem\t8000000\t6000000\t0\t0",
    "nic\tenp1s0\tdown\t-1\tunknown\t-\t-\t-\t-",
    "throttle\t0\t0",
    "edac\t3\t0",
    "nvme\tnvme0\tlive\tSamsung SSD 980",
])


def _device_messages():
    out = []
    for report in (REPORT_MANY_WARNINGS, REPORT_OTHER):
        found = device_performance.warnings(report)
        out += [(w["message"], "warnings()") for w in found]
        current = {"report": report, "warnings": found,
                   "temps": device_performance._hottest_per_chip(report["temps"])}
        out += [(r["value"], "rows()") for r in device_performance.rows(current)]
    return out


def _router(source, *, mac="aa:bb:cc:dd:ee:ff", lifetime=1800, managed=False, prefixes=(), dns=(), routes=()):
    return {
        "source": source, "mac": mac, "lifetime": lifetime, "managed": managed, "other": False,
        "first_seen": 1, "last_seen": 2, "count": 1,
        "prefixes": [{"prefix": p, "autonomous": True, "onlink": True, "valid": 86400, "preferred": 14400}
                     for p in prefixes],
        "routes": list(routes),
        "dns": [{"address": d, "lifetime": 600} for d in dns],
    }


IPV6_REPORT = {
    "written": time.time(), "checked_at": "2026-09-29T14:00:00Z", "iface": "enp1s0", "solicit": None,
    "routers": {
        "fe80::1": _router("fe80::1", prefixes=["2001:db8::/64"]),
        "fe80::2": _router("fe80::2", managed=True),
        "fe80::3": _router("fe80::3", lifetime=0, dns=["2001:db8::53"]),
        "fe80::4": _router("fe80::4", mac=None, lifetime=0, prefixes=["fd00:1::/64"]),
        "fe80::5": _router("fe80::5", lifetime=1800, prefixes=["fd00:2::/64"]),
        "fe80::6": _router("fe80::6", lifetime=0),
        "fe80::7": _router("fe80::7", lifetime=1800),
    },
}


def _ipv6_messages():
    out = [(f["message"], "findings()") for f in ipv6_watch.findings(IPV6_REPORT)]
    routers = [{**r, **ipv6_watch.classify(r)} for _, r in sorted(IPV6_REPORT["routers"].items())]
    for row in ipv6_watch.rows({"routers": routers}):
        out += [(part, "offers part") for part in row["offers"].split("; ")]
    return out


def _sni_login_messages(tmp_path, monkeypatch):
    from services import health as health_service
    import sni_router_config_sync
    auth = tmp_path / "stats-auth.cfg"
    auth.write_bytes(b"user admin password x\n")
    old = time.time() - 3600
    os.utime(auth, (old, old))
    out = []
    for status in (
        {"state": "applied", "sha256": "different", "at": "x", "detail": ""},
        {"state": "rejected", "sha256": None, "at": "x", "detail": "at startup"},
        {"state": "rejected", "sha256": None, "at": "x", "detail": "reload"},
    ):
        if status["sha256"] is None:
            import hashlib
            status = {**status, "sha256": hashlib.sha256(auth.read_bytes()).hexdigest()}
        monkeypatch.setattr(sni_router_config_sync, "read_status", lambda _path, s=status: s)
        out.append((health_service.sni_router_login_problem(str(auth), "unused"), "sni_router_login_problem()"))
    return out


def test_the_table_is_well_formed():
    ids = [p["id"] for p in PATTERNS]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for pid, _source, rx in COMPILED:
        assert HEALTH_JSON["diagnostics"].get(pid), f"health.json has no diagnostics.{pid}"
        for name in rx.groupindex:
            if name != "message":  # a nested message is translated recursively
                assert "{{" + name + "}}" in HEALTH_JSON["diagnostics"][pid], f"{pid} doesn't use {{{{{name}}}}}"


def test_every_dashboard_side_message_is_recognised_by_the_right_entry(tmp_path, monkeypatch):
    produced = [
        *_device_messages(),
        *_ipv6_messages(),
        *[(effect, "CRITICAL") for effect in host_tuning_status.CRITICAL.values()],
        *_sni_login_messages(tmp_path, monkeypatch),
    ]
    assert len(produced) > 40, "the generators stopped covering the branches"
    problems = []
    for message, family in produced:
        found = _first_match(message)
        if found is None:
            problems.append(f"no pattern for {message!r}")
        elif family not in found[1]:
            problems.append(f"{message!r} is taken by {found[0]} ({found[1]}), expected a {family} entry")
    assert not problems, "\n".join(problems)
