"""IPv6 on the network, for the Health page.

OptiGate filters IPv4 only, so the whole design assumes the LAN has no
IPv6. The host's IPv6 watch (diagnostic-poller/optigate-ipv6-watch.py)
records every router advertisement it hears -- see that script for the
file format -- and this module decides what each one means:

- "internet": the announcer offers a default route AND a way to get a
  public address (a global prefix devices may self-assign from, or
  DHCPv6-managed addresses). Devices can then reach IPv6 sites around
  every block, schedule and category. Critical.
- "dns": it announces an IPv6 DNS server (RDNSS). Devices that use it
  resolve names without AdGuard. Critical.
- "local": anything else, e.g. a smart-home hub (Thread/Matter border
  router) announcing only a local fd00::/8 prefix or no default route.
  Not a way around filtering by itself; noted, not alarmed.

docker-compose.yml bind-mounts the diagnostics directory read-only at
/diagnostics. check_once() records one system_events row when a finding
appears and one when it clears (same shape as device_performance.py)."""
from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
from pathlib import Path

import db
import system_events

log = logging.getLogger("ipv6_watch")

STATE_PATH = Path(os.environ.get("OG_DIAGNOSTICS_DIR", "/diagnostics")) / "ipv6"
STALE_AFTER_SECONDS = 60  # six missed 10-second rewrites
DEFAULT_INTERVAL_SECONDS = 60.0
EVENT_SOURCE = "ipv6_watch"

_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")


def _int(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse(text: str) -> dict | None:
    """The state file as a dict, or None if its header is missing or garbled."""
    lines = text.splitlines()
    try:
        header = lines[0].split()
        written = float(header[0])
    except (IndexError, ValueError):
        return None
    report: dict = {
        "written": written,
        "checked_at": header[1] if len(header) > 1 else None,
        "iface": header[2] if len(header) > 2 else None,
        "solicit": None, "routers": {},
    }
    routers = report["routers"]
    for line in lines[1:]:
        f = line.split("\t")
        kind = f[0]
        if kind == "solicit" and len(f) >= 3:
            report["solicit"] = {"at": _int(f[1]), "result": f[2]}
        elif kind == "router" and len(f) >= 9:
            routers[f[1]] = {
                "source": f[1], "mac": None if f[2] == "-" else f[2], "lifetime": _int(f[3]) or 0,
                "managed": f[4] == "1", "other": f[5] == "1",
                "first_seen": _int(f[6]), "last_seen": _int(f[7]), "count": _int(f[8]),
                "prefixes": [], "routes": [], "dns": [],
            }
        elif kind == "prefix" and len(f) >= 7 and f[1] in routers:
            routers[f[1]]["prefixes"].append({
                "prefix": f[2], "autonomous": f[3] == "1", "onlink": f[4] == "1",
                "valid": _int(f[5]) or 0, "preferred": _int(f[6]) or 0,
            })
        elif kind == "route" and len(f) >= 4 and f[1] in routers:
            routers[f[1]]["routes"].append({"prefix": f[2], "lifetime": _int(f[3]) or 0})
        elif kind == "dns" and len(f) >= 4 and f[1] in routers:
            routers[f[1]]["dns"].append({"address": f[2], "lifetime": _int(f[3]) or 0})
    return report


def _is_global(prefix: str) -> bool:
    try:
        return ipaddress.IPv6Network(prefix, strict=False).subnet_of(_GLOBAL_UNICAST)
    except (ValueError, TypeError):
        return False


def _routes_to_internet(prefix: str) -> bool:
    """A route information option covering (part of) the public internet."""
    try:
        return ipaddress.IPv6Network(prefix, strict=False).overlaps(_GLOBAL_UNICAST)
    except (ValueError, TypeError):
        return False


def classify(router: dict) -> dict:
    """{"internet": bool, "dns": [addresses], "public_prefixes": [...],
    "local_prefixes": [...], "offers_route": bool} for one announcer."""
    live_prefixes = [p for p in router["prefixes"] if p["valid"] > 0]
    public = [p["prefix"] for p in live_prefixes if p["autonomous"] and _is_global(p["prefix"])]
    local = [p["prefix"] for p in live_prefixes if p["prefix"] not in public]
    offers_route = router["lifetime"] > 0 or any(
        r["lifetime"] > 0 and _routes_to_internet(r["prefix"]) for r in router["routes"])
    return {
        "offers_route": offers_route,
        "public_prefixes": public,
        "local_prefixes": local,
        "internet": offers_route and bool(public or router["managed"]),
        "dns": [d["address"] for d in router["dns"] if d["lifetime"] > 0],
    }


def _who(router: dict) -> str:
    return f"{router['source']} ({router['mac']})" if router["mac"] else router["source"]


def findings(report: dict) -> list[dict]:
    """Every current finding as {"key", "message", "critical"}; `key` is
    stable while it lasts, so events fire once per incident."""
    out = []
    for source, router in sorted(report["routers"].items()):
        c = classify(router)
        who = _who(router)
        if c["internet"]:
            how = (f"prefix {', '.join(c['public_prefixes'])}" if c["public_prefixes"]
                   else "addresses handed out by DHCPv6")
            out.append({"key": f"internet:{source}", "critical": True,
                        "message": f"{who} is offering IPv6 internet access ({how}). OptiGate filters only IPv4, "
                                   "so a device that takes an IPv6 address can reach IPv6 sites around every "
                                   "block, schedule and category."})
        if c["dns"]:
            out.append({"key": f"dns:{source}", "critical": True,
                        "message": f"{who} is announcing an IPv6 DNS server ({', '.join(c['dns'])}). Devices "
                                   "that use it look names up without AdGuard, so DNS blocking doesn't apply "
                                   "to them."})
        if not c["internet"] and not c["dns"]:
            what = (f"only local addresses ({', '.join(c['local_prefixes'])})" if c["local_prefixes"]
                    else "no addresses")
            route = "" if c["offers_route"] else " and no route to the internet"
            out.append({"key": f"local:{source}", "critical": False,
                        "message": f"{who} is announcing IPv6 with {what}{route} -- typical of a smart-home hub "
                                   "(Thread/Matter). Not a way around filtering on its own."})
    return out


def status(path: Path | None = None, now: float | None = None) -> dict:
    """{"state": "clear" | "notice" | "exposed" | "stale" | "not_installed",
    "report", "findings", "routers" (list with their classification), "age_seconds"}.
    An unreadable or garbled file is stale."""
    now = time.time() if now is None else now
    path = STATE_PATH if path is None else path
    empty = {"report": None, "findings": [], "routers": [], "age_seconds": None}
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
    found = findings(report)
    if age > STALE_AFTER_SECONDS:
        state = "stale"
    elif any(f["critical"] for f in found):
        state = "exposed"
    elif found:
        state = "notice"
    else:
        state = "clear"
    routers = [{**r, **classify(r)} for _, r in sorted(report["routers"].items())]
    return {"state": state, "report": report, "findings": found, "routers": routers, "age_seconds": int(age)}


def _iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def rows(current: dict) -> list[dict]:
    """The Health card's table, one row per announcer:
    [{"source", "mac", "offers", "last_seen" (ISO UTC), "critical"}]."""
    out = []
    for r in current.get("routers") or []:
        parts = []
        if r["public_prefixes"]:
            parts.append(f"public addresses from {', '.join(r['public_prefixes'])}")
        if r["managed"]:
            parts.append("addresses by DHCPv6")
        if r["local_prefixes"]:
            parts.append(f"local addresses from {', '.join(r['local_prefixes'])}")
        if r["dns"]:
            parts.append(f"DNS server {', '.join(r['dns'])}")
        parts.append("a route to the internet" if r["offers_route"] else "no route to the internet")
        out.append({"source": r["source"], "mac": r["mac"] or "", "offers": "; ".join(parts),
                    "last_seen": _iso(r["last_seen"]), "critical": r["internet"] or bool(r["dns"])})
    return out


def last_asked(current: dict) -> dict | None:
    """{"at" (ISO UTC), "ok", "result"} for the last router solicitation, or None."""
    report = current.get("report")
    solicit = report and report["solicit"]
    if not solicit:
        return None
    return {"at": _iso(solicit["at"]), "ok": solicit["result"] == "ok", "result": solicit["result"]}


def check_once(conn, previous: dict | None, path: Path | None = None, now: float | None = None) -> dict:
    """Logs an event for each finding that just appeared or cleared and
    returns the findings for the next call. A stale or missing file changes
    nothing, so open findings stay open across it. The first check after
    the dashboard starts counts existing findings as new."""
    previous = previous or {}
    current = status(path, now)
    if current["state"] in ("stale", "not_installed"):
        return previous
    active = {f["key"]: f for f in current["findings"]}
    for key, f in active.items():
        if key not in previous:
            system_events.log_event(conn, EVENT_SOURCE, "error" if f["critical"] else "info", f["message"])
    for key, f in previous.items():
        if key not in active:
            system_events.log_event(conn, EVENT_SOURCE, "recovery", f"No longer seen: {f['message']}")
    return active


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
                    log.exception("IPv6 watch check failed -- retrying next cycle")
                if stop.wait(interval):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="ipv6-watch", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread
