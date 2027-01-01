"""Interception-health helpers shared by the Health page, the sidebar
badges (legacy render() and the API's /meta) -- the internal planning notes. Moved
verbatim from dashboard.py (the private names there are aliases now);
step 11 moves the rest of the Health page's logic here."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import access_log_writer
import category_fetch
import db
import device_performance
import diagnostic_poller_status
import host_tuning_status
import interception_off
import ipv6_watch
import nic_health
import system_events
from router_change import RouterChange
from services import admin, dns_health, technitium
from services.dns_pinning import RowStatus
from services.nic_live import NicLiveMonitor
from services.result import Notice, ServiceError
from services.safety_checker import SafetyChecker
from services.timefmt import iso_utc


# Both the controller's reconcile loop and nftables-manager's poll loop
# default to a 5s interval (controller/main.py's --poll-interval,
# phase3/nftables-manager's -poll-interval); 30s is 6x that -- generous
# enough to absorb normal jitter/startup without false-flagging, tight
# enough to surface a genuinely dead process well within one dashboard
# reload. See health_page()'s docstring-equivalent comment below for why
# staleness needs its own check at all (a dead process can't self-report).
HEALTH_STALE_AFTER_SECONDS = 30

# The filtering area when the controller has failed, by its still_intercepting.
CONTROLLER_FAILED = {False: "nothing_filtered", True: "fail_open", None: "maybe_unfiltered"}
# Instead of those while arp-worker refuses a router with another hardware address (internal #823).
ROUTER_CHANGED = "router_changed"

# The Overview's dns area while the controller's Technitium-trouble alert is raised.
TECHNITIUM_TROUBLE = "technitium_trouble"

# controller/sni_router_sync.py reports only every 30 s (and waits a full
# interval after each run), so the shared 30 s threshold flagged a healthy
# SNI-routing card "stale" for part of every cycle (internal #88). Three missed
# cycles, like the 6x margin above.
SNI_ROUTER_STALE_AFTER_SECONDS = 90

# Badge classes reuse the report page's allowed/blocked/pending palette --
# green for healthy, red for fail-open, amber for repair-only (ARP side
# only; nft_mode has no repair_only state), gray for not-yet-started. Fully
# static, so it's a module-level constant (like HEALTH_STALE_AFTER_SECONDS
# above) rather than rebuilt inside health_page() on every request.
HEALTH_MODE_BADGE_CLASS = {
    "running": "allowed", "fail_open": "blocked",
    "repair_only": "pending", "stopped": "mode-trusted",
}


def is_stale(last_healthy_at: str | None, after_seconds: int = HEALTH_STALE_AFTER_SECONDS) -> bool:
    if not last_healthy_at:
        return False  # "never reported" has its own, separate message
    return last_healthy_at < db.iso_secs_ago(after_seconds)


def subsystem_stale(
    mode: str, last_healthy_at: str | None, after_seconds: int = HEALTH_STALE_AFTER_SECONDS,
    last_reported_at: str | None = None,
) -> bool:
    """True when this subsystem's last_healthy_at has gone stale -- but
    only when it isn't ALREADY reporting fail_open, which is its own,
    stronger, explicit signal with its own UI treatment (see
    HEALTH_BODY's fail_open branch vs. its stale branch). A crashed or
    crash-looping process can't write its own fail_open row: the
    reporting call lives in the same process that died, so `mode`/
    `nft_mode` stay frozen at whatever they were the moment it went
    down, with an ever-more-outdated last_healthy_at. Only wall-clock
    staleness on last_healthy_at itself can catch that; the mode column
    alone cannot, by construction."""
    if last_reported_at:
        # Every report stamps this, fail_open included (internal #119): a process
        # that stops reporting is stale whatever its last mode was.
        return is_stale(last_reported_at, after_seconds)
    return mode != "fail_open" and is_stale(last_healthy_at, after_seconds)


def subsystem_unhealthy(mode: str, last_healthy_at: str | None, last_reported_at: str | None = None) -> bool:
    """True when this subsystem is either explicitly fail_open or stale
    -- the one predicate both the sidebar alarm badge
    (interception_down(), below) and the health page itself
    (dashboard.health_page()) need, expressed once
    instead of independently in two different shapes that could drift
    apart."""
    return mode == "fail_open" or subsystem_stale(mode, last_healthy_at, last_reported_at=last_reported_at)


def subsystem_is_up(mode: str, stale: bool) -> bool:
    """Whether this subsystem's own container is (probably) actually
    running right now -- used for the Health page's "run this command"
    toggle in place of a riskier dashboard-driven start/stop control:
    granting the dashboard container Docker socket access to actually
    flip these containers itself was explicitly declined.
    `running`/`fail_open`/`repair_only` all
    mean the process is actively self-reporting, even if degraded --
    only an explicitly `stopped` mode (the schema default, never
    actually written by any real code path today, but a legitimate
    value per the CHECK constraint) or a stale (frozen -- presumably
    crashed) status count as "down" here. Callers must also treat a
    missing `runtime_row` entirely as down (this function assumes one
    exists)."""
    return mode in ("running", "fail_open", "repair_only") and not stale


def get_runtime_row(conn):
    """The interception_runtime singleton row, in full -- shared by
    interception_down() (which only needs a subset, for the sidebar alarm
    badge) and dashboard.health_page() (which needs all of it), so the row is only ever
    queried once per request instead of twice against the same
    `singleton_id = 1` primary-key lookup."""
    return conn.execute(
        "SELECT mode, last_healthy_at, fail_open_reason, still_intercepting, applied_generation, "
        "nft_mode, nft_last_healthy_at, nft_fail_reason, "
        "sni_router_mode, sni_router_last_healthy_at, sni_router_fail_reason, "
        "last_reported_at, nft_last_reported_at, sni_router_last_reported_at "
        "FROM interception_runtime WHERE singleton_id = 1"
    ).fetchone()


def interception_down(conn) -> bool:
    """The sidebar alarm badge: only for an interception layer that's
    actually enabled (a row exists) and either explicitly fail-open or
    stale (see subsystem_unhealthy -- a crashed process can't self-report,
    so a frozen last_healthy_at is its own signal). A missing row just
    means the optional `interception` compose profile isn't running at
    all, which is a normal deployment shape and shouldn't nag every page
    with a "!" badge. (Was inlined in dashboard.render().)"""
    row = get_runtime_row(conn)
    return bool(row) and (
        subsystem_unhealthy(row["mode"], row["last_healthy_at"], row["last_reported_at"])
        or subsystem_unhealthy(row["nft_mode"], row["nft_last_healthy_at"], row["nft_last_reported_at"])
    )


def pending_approval_count(conn) -> int:
    """The Report nav badge. (Was inlined in dashboard.render().)"""
    return conn.execute(
        "SELECT COUNT(*) c FROM access_log WHERE approval_requested_at IS NOT NULL"
    ).fetchone()["c"]


# ---- Health page helpers, moved from dashboard.py (the internal planning notes) ----

def arp_stall_duration_display(started_at: str, ended_at: str | None, note: str | None = None) -> str:
    """Human-readable elapsed time for one arp_stall_incidents row --
    "ongoing" while still open, "unknown" when a controller restart
    closed it (its end was never seen), otherwise a whole-second duration
    between started_at/ended_at (both db.now_iso()-format UTC
    timestamps, see that function's own docstring)."""
    if not ended_at:
        return "ongoing"
    if note == db.ARP_STALL_RESTART_NOTE:
        return "unknown"
    start = datetime.strptime(started_at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    end = datetime.strptime(ended_at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    seconds = max(0, int((end - start).total_seconds()))
    minutes, secs = divmod(seconds, 60)
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def recent_arp_stall_incidents(conn, limit: int = 20) -> list[dict]:
    """The most recent ARP-poisoning stall incidents (controller/
    arp_stall_detector.py, OptiGate#25), newest first, with a
    precomputed human-readable duration -- see HEALTH_BODY's own card
    for how this is rendered."""
    rows = conn.execute(
        "SELECT target_ip, target_mac, device_label, started_at, ended_at, "
        "stalled_sent_count, resumed_sent_count, note "
        "FROM arp_stall_incidents ORDER BY started_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [
        {**dict(row), "duration_display": arp_stall_duration_display(row["started_at"], row["ended_at"], row["note"])}
        for row in rows
    ]


NIC_HEALTH_BASELINE_SETTING_KEY = "nic_health_baseline"


def get_nic_baseline(conn) -> dict | None:
    """The admin's last "Reset counters" click on the Health page, if
    any -- see common/nic_health.py's `with_baseline()` docstring for
    why this exists (the real kernel counters only reset on an
    interface bounce/reboot, never on demand). Stored as one JSON blob
    under a single settings key rather than three separate keys so a
    reset is always all-or-nothing -- there's no interleaving where a
    reader could see a new interface/timestamp paired with a stale
    counter value from the PREVIOUS baseline."""
    raw = db.get_setting(conn, NIC_HEALTH_BASELINE_SETTING_KEY)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def device_view() -> dict:
    """The Health page's Device performance card (internal #35)."""
    current = device_performance.status()
    return {**current, "rows": device_performance.rows(current)}


DNS_PINNING_MODES = ("off", "report")
DNS_PINNING_ROWS_SHOWN = 50
# nftables-manager reports once a minute; three missed reports is stale.
DNS_PINNING_STALE_AFTER_SECONDS = 180
_DNS_PINNING_TRAFFIC = {("tcp", 443): "HTTPS", ("tcp", 80): "HTTP", ("udp", 443): "QUIC"}
_UNPINNED_KEEP_SECONDS = 24 * 3600  # nftables-manager's unpinnedKeep


def dns_pinning_view(conn) -> dict:
    """The Health page's DNS-pinned connections card (internal #134): the mode,
    nftables-manager's last status report, and its latest findings with
    each device's name."""
    mode = db.get_setting(conn, "dns_pinning_mode", "off")
    if mode not in DNS_PINNING_MODES:
        mode = "off"
    try:
        status = json.loads(db.get_setting(conn, "dns_pinning_status") or "null")
    except ValueError:
        status = None
    if not isinstance(status, dict):
        status = None
    stale = False
    if status and status.get("at"):
        stale = str(status["at"]) < db.iso_secs_ago(DNS_PINNING_STALE_AFTER_SECONDS)
    total = conn.execute("SELECT COUNT(*) FROM dns_unpinned").fetchone()[0]
    rows = []
    for r in conn.execute(
        "SELECT u.device_ip, u.dst_ip, u.proto, u.dport, u.attempts, u.expires_in_s, u.observed_at, "
        "       MIN(d.id) AS device_id, MIN(COALESCE(NULLIF(d.label, ''), d.mac_address)) AS device_name "
        "FROM dns_unpinned u "
        "LEFT JOIN device_bindings b ON b.ipv4_address = u.device_ip AND b.active = 1 "
        "LEFT JOIN devices d ON d.id = b.device_id "
        "GROUP BY u.device_ip, u.dst_ip, u.proto, u.dport "
        "ORDER BY u.attempts DESC, u.device_ip, u.dst_ip LIMIT ?",
        (DNS_PINNING_ROWS_SHOWN,),
    ):
        row = dict(r)
        row["traffic"] = _DNS_PINNING_TRAFFIC.get((row["proto"], row["dport"]), f"{row['proto']}/{row['dport']}")
        row["last_attempt"] = row["observed_at"]
        if row["expires_in_s"] is not None:
            try:
                observed = datetime.strptime(row["observed_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                last = observed - timedelta(seconds=max(0, _UNPINNED_KEEP_SECONDS - row["expires_in_s"]))
                row["last_attempt"] = last.strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass
        rows.append(row)
    # internal #134 phase 2: each row's status, and every row's for the counts.
    status_of = RowStatus(conn)
    for row in rows:
        row["status"] = status_of.of(row["device_ip"], row["dst_ip"])
    counts = {"recorded": 0, "blocked": 0, "expected": 0}
    for r in conn.execute("SELECT device_ip, dst_ip FROM dns_unpinned"):
        counts[status_of.of(r["device_ip"], r["dst_ip"])] += 1
    return {"mode": mode, "status": status, "stale": stale, "rows": rows, "total": total, "counts": counts,
            "blocking_devices": status_of.enforced_count}


# sni-router's HAProxy stats page is fixed at this port (see
# sni-router/entrypoint.sh's own stats frontend), so there's nothing to
# look up.
SNI_ROUTER_STATS_PORT = 8404


def sni_router_stats_url(browser_host: str) -> str:
    """Best-effort link to sni-router's own HAProxy stats page (a separate
    escape hatch with a password of its own, sni-router/entrypoint.sh). Uses the
    host the browser used to reach the dashboard -- the dashboard and
    sni-router run on the same box -- on sni-router's fixed stats port.
    (Was dashboard._sni_router_stats_url(), which read request.host itself.)"""
    return f"http://{browser_host.split(':')[0]}:{SNI_ROUTER_STATS_PORT}/haproxy-stats"


def sni_router_live_stats(conn) -> dict[str, int] | None:
    """The most recently captured sni-router traffic-visibility numbers
    -- how many connections have landed on `squid_backend` vs.
    `direct_backend` since that container last started, for the Health
    page's own summary line. Read from the `settings` table
    (`sni_router_stat_squid_backend`/`sni_router_stat_direct_backend`),
    written every sync cycle by controller/sni_router_sync.py, which
    already has the necessary access to sni-router's `level admin`
    runtime socket -- deliberately NOT read directly from that socket
    here: this dashboard container runs as an unprivileged `proxy` user
    (see dashboard/Dockerfile), and loosening the admin socket's own
    permissions just so this one cosmetic display could reach it
    directly would be a real, unnecessary security tradeoff for a
    "nice to have" feature. A few seconds of staleness (one sync
    interval, ~30s) is a fine price for keeping that socket root-only.

    Returns None if nothing's been captured yet (a fresh install, or
    the interception profile has never run) -- this is a bonus display
    on top of the real up/down health signal above, never required."""
    squid = db.get_setting(conn, "sni_router_stat_squid_backend")
    direct = db.get_setting(conn, "sni_router_stat_direct_backend")
    if squid is None and direct is None:
        return None
    try:
        return {
            "squid_backend": int(squid) if squid is not None else 0,
            "direct_backend": int(direct) if direct is not None else 0,
        }
    except ValueError:
        return None


def interception_controller_is_up(conn) -> bool:
    """Whether the `controller` process (where network_sweep.py's own
    background loop actually lives) is up and self-reporting right now
    -- reuses the EXACT same interception_runtime.mode/last_healthy_at
    liveness check the Health page already relies on
    (get_runtime_row()/is_stale()/subsystem_is_up(), all defined
    above), rather than inventing a second way to answer "is this
    process actually alive." `nft_mode`/`nft_last_healthy_at` (the
    OTHER half of that same row) is nftables-manager's own, separate
    process's health -- irrelevant here, since network_sweep.py runs
    inside `controller` itself, not nftables-manager.

    A missing runtime_row (a brand-new install where controller has
    genuinely never run even once) counts as down, same as a stale one."""
    row = get_runtime_row(conn)
    if row is None:
        return False
    # The same staleness rule as the Health page (internal #119): it used raw
    # is_stale(last_healthy_at), so a live controller in fail_open for
    # over 30 s counted as down here while Health said it was running.
    return subsystem_is_up(
        row["mode"], subsystem_stale(row["mode"], row["last_healthy_at"], last_reported_at=row["last_reported_at"])
    )


# ---- The Health page as JSON (the internal planning notes §2-3) ----
#
# health_view() returns data (modes, flags, timestamps, numbers), not
# sentences -- except diagnostic strings that already come from other
# modules/processes (fail reasons, relay/login problems, device warnings
# and row values, IPv6 findings/offers, host-tuning effects), which are
# sent as-is and localised by the SPA's message lookup table. Every section
# is built from an explicit key list: this is the API contract.

def _subsystem(row, prefix: str, stale_after: int) -> dict:
    mode = row[f"{prefix}mode"]
    stale = subsystem_stale(
        mode, row[f"{prefix}last_healthy_at"], stale_after,
        last_reported_at=row[f"{prefix}last_reported_at"],
    )
    return {
        "mode": mode,
        "stale": stale,
        "up": subsystem_is_up(mode, stale),
        "badge": "pending" if stale else HEALTH_MODE_BADGE_CLASS.get(mode, "mode-trusted"),
        "last_healthy_at": iso_utc(row[f"{prefix}last_healthy_at"]),
    }


def _interception_json(conn, row) -> dict | None:
    if not row:
        return None  # the "Not running" card
    controller = _subsystem(row, "", HEALTH_STALE_AFTER_SECONDS)
    nft = _subsystem(row, "nft_", HEALTH_STALE_AFTER_SECONDS)
    sni = _subsystem(row, "sni_router_", SNI_ROUTER_STALE_AFTER_SECONDS)
    return {
        "controller": {
            **controller,
            "fail_open_reason": row["fail_open_reason"],
            "still_intercepting": None if row["still_intercepting"] is None else bool(row["still_intercepting"]),
            "applied_generation": row["applied_generation"],
            "toggle_command": ("docker compose stop controller arp-worker" if controller["up"]
                               else "docker compose up -d controller arp-worker"),
        },
        "nftables": {
            **nft,
            "fail_reason": row["nft_fail_reason"],
            "toggle_command": ("docker compose stop nftables-manager" if nft["up"]
                               else "docker compose up -d nftables-manager"),
        },
        "sni_router": {
            **sni,
            "fail_reason": row["sni_router_fail_reason"],
            # Recorded by controller/sni_router_sync.py; only meaningful while
            # that loop is live (same rule as the classic page).
            "relay_problem": (db.get_setting(conn, "sni_router_relay_problem")
                              if row["sni_router_mode"] == "running" and not sni["stale"] else None),
            "left_out_rules": db.get_setting(conn, "sni_router_left_out_rules"),
        },
    }


def _dns_pinning_json(conn) -> dict:
    view = dns_pinning_view(conn)
    status = view["status"]
    return {
        "mode": view["mode"],
        "stale": view["stale"],
        "total": view["total"],
        "counts": view["counts"],
        "blocking_devices": view["blocking_devices"],
        "shown_limit": DNS_PINNING_ROWS_SHOWN,
        "status": None if not status else {
            "at": iso_utc(status.get("at")),
            "learner_alive": bool(status.get("learner_alive")),
            "addresses": status.get("addresses"),
            "replies": status.get("replies"),
            "snapshot_error": status.get("snapshot_error") or None,
        },
        "rows": [
            {
                "device_id": r["device_id"], "device_name": r["device_name"], "device_ip": r["device_ip"],
                "dst_ip": r["dst_ip"], "traffic": r["traffic"], "attempts": r["attempts"],
                "last_attempt": iso_utc(r["last_attempt"]), "status": r["status"],
            }
            for r in view["rows"]
        ],
    }


def _dns_json(conn, *, check_reachable: bool) -> dict:
    """The DNS server card. Only GET /health asks Technitium whether it
    answers: /meta's summary stays free of network calls, and a stopped
    Technitium still shows there within 30 s, as a stale status.json."""
    client = technitium.TechnitiumEndpoint().client(timeout=technitium.HEALTH_CHECK_TIMEOUT)
    return dns_health.DnsHealthView(conn).to_json(
        configured=client is not None,
        reachable=dns_health.DnsHealthView.reachable(client) if check_reachable else None,
        controller_up=interception_controller_is_up(conn),
    )


def _arp_stalls_json(conn) -> dict:
    return {
        "detector_enabled": db.get_setting(conn, "arp_stall_detector_enabled", "1") == "1",
        "incidents": [
            {
                "target_ip": inc["target_ip"], "target_mac": inc["target_mac"],
                "device_label": inc["device_label"], "note": inc["note"],
                "stalled_sent_count": inc["stalled_sent_count"],
                "resumed_sent_count": inc["resumed_sent_count"],
                "started_at": iso_utc(inc["started_at"]), "ended_at": iso_utc(inc["ended_at"]),
                # False when a controller restart closed it: ended_at is
                # only when the new controller noticed, not the real end.
                "end_seen": inc["note"] != db.ARP_STALL_RESTART_NOTE,
            }
            for inc in recent_arp_stall_incidents(conn)
        ],
    }


# Dropped Report rows are "worth a look" for this long after the last drop.
REPORT_LOG_RECENT_SECONDS = 24 * 60 * 60


def _report_log_json(conn) -> dict:
    """Rows the Squid helpers' log writers dropped because their queue was
    full (common/access_log_writer.py): the Report has gaps, filtering
    was unaffected."""
    try:
        dropped = int(db.get_setting(conn, access_log_writer.DROPPED_ROWS_SETTING, "0") or 0)
    except ValueError:
        dropped = 0

    return {
        "dropped": dropped,
        "last_dropped_at": iso_utc(db.get_setting(conn, access_log_writer.DROPPED_AT_SETTING)),
    }


# The NIC's missed/dropped counters are judged as a share of the packets
# it received, not by being non-zero: a box forwarding at line rate drops
# a few frames in short bursts (production 2026-10-02: ~0.02% over a week,
# TCP retransmits them, nothing an admin would notice), which is a
# capacity ceiling, not a fault. Five times that is worth a look; 1% means
# something really is wrong. Below NIC_LOSS_MIN_PACKETS received the rate
# isn't judged, so a few misses right after a reset can't flag it.
NIC_LOSS_WARN_RATIO = 0.001
NIC_LOSS_BAD_RATIO = 0.01
NIC_LOSS_MIN_PACKETS = 100_000


# How long Health says the category lists are downloading after a
# restore asked for them, before it calls the ones still empty empty
# (internal #356). The download takes a minute or two (70 s on production's
# 18 lists); the controller checks for the request every minute.
CATEGORY_DOWNLOAD_WAIT_SECONDS = 15 * 60


def _category_lists_json(conn) -> dict:
    """The downloaded category lists: how many categories have one, which
    of those hold no downloaded domain (their sites aren't blocked), and
    the download a restore asked for that hasn't finished yet (internal #356)."""
    rows = conn.execute(
        "SELECT c.name, EXISTS(SELECT 1 FROM category_domains d WHERE d.category_id = c.id "
        "AND d.source = 'subscription') AS filled FROM categories c "
        "WHERE c.subscription_url IS NOT NULL AND c.subscription_url != '' ORDER BY c.name"
    ).fetchall()
    return {
        "subscriptions": len(rows),
        "empty": [r["name"] for r in rows if not r["filled"]],
        "download_requested_at": category_fetch.sync_pending(conn),
    }


def format_loss_rate(rate: float) -> str:
    """"0.02%", "1.2%": two significant figures, never scientific notation."""
    percent = rate * 100
    if 0 < percent < 0.01:
        return "<0.01%"
    return f"{percent:.2g}%"


def nic_loss(nic: dict) -> dict:
    """`{"lost", "packets", "rate", "basis"}` for the NIC card and the
    Overview: since the admin's last counter reset when that baseline has
    a packet count, else the NIC's lifetime counters. `rate` is the share
    of packets lost (None when nothing was received)."""
    since_packets = nic.get("rx_packets_since_baseline")
    if nic.get("baseline_set_at") and since_packets is not None:
        lost = (nic.get("rx_missed_errors_since_baseline") or 0) + (nic.get("rx_dropped_since_baseline") or 0)
        packets, basis = since_packets, "since_reset"
    else:
        lost = (nic.get("rx_missed_errors") or 0) + (nic.get("rx_dropped") or 0)
        packets, basis = nic.get("rx_packets") or 0, "lifetime"
    total = packets + lost
    return {"lost": lost, "packets": packets, "rate": lost / total if total else None, "basis": basis}


def _nic_json(conn) -> dict:
    nic = nic_health.with_baseline(nic_health.nic_load_status(), get_nic_baseline(conn))
    return {
        "available": bool(nic.get("available")),
        "interface": nic.get("interface"),
        "rps_enabled": nic.get("rps_enabled"),
        "rx_missed_errors": nic.get("rx_missed_errors"),
        "rx_dropped": nic.get("rx_dropped"),
        "baseline_set_at": iso_utc(nic.get("baseline_set_at")),
        "rx_missed_errors_since_baseline": nic.get("rx_missed_errors_since_baseline"),
        "rx_dropped_since_baseline": nic.get("rx_dropped_since_baseline"),
        "counters_reset_since_baseline": bool(nic.get("counters_reset_since_baseline")),
        "interface_changed_since_baseline": bool(nic.get("interface_changed_since_baseline")),
        "rx_packets": nic.get("rx_packets"),
        "rx_packets_since_baseline": nic.get("rx_packets_since_baseline"),
        "loss": nic_loss(nic) if nic.get("available") else None,
    }


def _diagnostic_poller_json() -> dict:
    diag = diagnostic_poller_status.status()
    return {
        "state": diag["state"],
        "age_seconds": diag["age_seconds"],
        "last_heartbeat": iso_utc(diag["last_heartbeat"]),
        "interface": diag["interface"] if diag["interface"] not in (None, "none") else None,
    }


def _device_performance_json() -> dict:
    view = device_view()
    report = view.get("report")
    return {
        "state": view["state"],
        "checked_at": iso_utc(report.get("checked_at")) if report else None,
        "warnings": [{"message": w["message"], "critical": bool(w["critical"])} for w in view["warnings"]],
        "rows": [{"what": r["what"], "value": r["value"], "warn": bool(r["warn"])} for r in view["rows"]],
    }


def _ipv6_json() -> dict:
    current = ipv6_watch.status()
    report = current.get("report")
    asked = ipv6_watch.last_asked(current)
    return {
        "state": current["state"],
        "age_seconds": current["age_seconds"],
        "iface": report.get("iface") if report else None,
        "checked_at": iso_utc(report.get("checked_at")) if report else None,
        "findings": [{"message": f["message"], "critical": bool(f["critical"])} for f in current["findings"]],
        "rows": [
            {"source": r["source"], "mac": r["mac"], "offers": r["offers"],
             "last_seen": iso_utc(r["last_seen"]), "critical": bool(r["critical"])}
            for r in ipv6_watch.rows(current)
        ],
        "asked": None if not asked else {
            "at": iso_utc(asked["at"]), "ok": bool(asked["ok"]), "result": asked["result"],
        },
    }


def _host_tuning_json() -> dict:
    tuning = host_tuning_status.status()
    return {
        "state": tuning["state"],
        "checked_at": iso_utc(tuning["checked_at"]),
        "checks": [
            {"name": c["name"], "expected": c["expected"], "actual": c["actual"], "ok": bool(c["ok"]),
             "critical": bool(c["critical"]), "effect": c["effect"] or None}
            for c in tuning["checks"]
        ],
        "bad_count": len(tuning["bad"]),
    }


# ---- System > Health: one plain status per part of the box ----

# An ARP-stall incident with no end is only "happening now" if it started
# this recently. The detector keeps open incidents in memory, so one that
# was open when the controller restarted is never closed; an old open row
# is shown as "no end recorded", not as a live outage. (The detector now
# closes those when it starts; this covers a controller that predates that.)
ARP_STALL_ONGOING_WINDOW_SECONDS = 2 * 3600
# A closed incident is worth a look for a day, then it's history.
ARP_STALL_RECENT_SECONDS = 24 * 3600


def _age_seconds(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    try:
        then = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (now - then).total_seconds()


def _area(area: str, tone: str, state: str, page: str, anchor: str, *, count: int = 0,
          items: list[str] | None = None, params: dict | None = None) -> dict:
    """tone: ok (green), warn (worth a look), bad (needs fixing), off (not
    set up / not reporting). `items` names what is affected (a device, a
    setting, a subsystem) -- the SPA lists them; `anchor` is the detail
    card's id on `page`; `params` are extra values for the state's wording
    (e.g. a loss rate)."""
    return {"area": area, "tone": tone, "state": state, "count": count, "items": items or [],
            "params": params or {}, "page": page, "anchor": anchor}


def _safety_checker_area(checker: dict) -> dict:
    """Worth a look only while a phone is scanned: nothing else uses the checker."""
    phones = checker["phones"]
    if not phones:
        return _area("safety_checker", "off", "not_needed", "host", "safety-checker")
    if checker["state"] == SafetyChecker.RUNNING:
        return _area("safety_checker", "ok", "running", "host", "safety-checker")
    return _area("safety_checker", "warn", checker["state"], "host", "safety-checker",
                 count=len(phones), items=phones)


def _dns_area(dns: dict) -> dict:
    """The DNS server card's state, or the controller's Technitium-trouble alert in its own words
    (`params.message`) while it is raised. Only the controller clears the alert, so without it the
    card's not_running wins over a stored one. The card's affected items stay either way."""
    counts = {
        dns_health.SKIPPED_REGEX: dns["skipped_regex_count"],
        dns_health.EVENTS_DROPPED: dns["events_dropped"],
    }
    items = [dns["policy_error"]] if dns["state"] == "policy_error" else []
    count = counts.get(dns["state"], 0)
    if dns["alert"] and dns["state"] != dns_health.NOT_RUNNING:
        return _area("dns", "bad", TECHNITIUM_TROUBLE, "interception", "dns", count=count, items=items,
                     params={"message": dns["alert"]["message"]})
    return _area("dns", dns["tone"], dns["state"], "interception", "dns", count=count, items=items)


def health_summary(view: dict, now: datetime | None = None) -> list[dict]:
    """Plain-language status of each part, from the same data the detail
    cards show. Used by System > Health and the sidebar's "!" (any "bad")."""
    now = now or datetime.now(timezone.utc)
    out = []

    i = view["interception"]
    if not i:
        out.append(_area("filtering", "warn", "not_running", "interception", "interception"))
    else:
        names = {"controller": "controller", "nftables": "nftables-manager", "sni_router": "sni-router"}
        failed = [names[k] for k in names if i[k]["mode"] == "fail_open"]
        stale = [names[k] for k in names if i[k]["stale"] and i[k]["mode"] != "fail_open"]
        reduced = [names[k] for k in names
                   if not i[k]["stale"] and i[k]["mode"] not in ("running", "fail_open")]
        if names["controller"] in failed:
            controller = i["controller"]
            reason = controller["fail_open_reason"]
            state = (ROUTER_CHANGED if RouterChange.named_in(reason)
                     else CONTROLLER_FAILED[controller["still_intercepting"]])
            out.append(_area("filtering", "bad", state,
                             "interception", "interception", items=failed + ([reason] if reason else [])))
        elif failed:
            # The other two keep what they last applied.
            out.append(_area("filtering", "bad", "fail_open", "interception", "interception", items=failed))
        elif stale:
            out.append(_area("filtering", "bad", "stale", "interception", "interception", items=stale))
        elif view.get("interception_off"):
            # Turned off from the dashboard (internal #142): nftables-manager then
            # reports stopped too, which is the off, not a fault.
            out.append(_area("filtering", "warn", "turned_off", "interception", "interception"))
        elif reduced:
            out.append(_area("filtering", "warn", "degraded", "interception", "interception", items=reduced))
        else:
            out.append(_area("filtering", "ok", "running", "interception", "interception"))

    out.append(_dns_area(view["dns"]))

    pin = view["dns_pinning"]
    if pin["mode"] == "off":
        out.append(_area("dns_pinning", "off", "off", "interception", "dns-pinning"))
    elif pin["stale"]:
        out.append(_area("dns_pinning", "warn", "stale", "interception", "dns-pinning"))
    elif pin["counts"]["recorded"]:
        # Allow-listed destinations are expected and refused ones didn't get
        # through (internal #134 phase 2): only the rest are worth a look.
        out.append(_area("dns_pinning", "warn", "devices_found", "interception", "dns-pinning",
                         count=pin["counts"]["recorded"]))
    else:
        out.append(_area("dns_pinning", "ok", "none_found", "interception", "dns-pinning"))

    arp = view["arp_stalls"]
    if not arp["detector_enabled"]:
        out.append(_area("arp_stalls", "off", "off", "interception", "arp-stalls"))
    else:
        def who(inc):
            return f"{inc['device_label']} ({inc['target_ip']})" if inc["device_label"] else inc["target_ip"]

        open_ = [x for x in arp["incidents"] if not x["ended_at"]]
        live = [x for x in open_ if (_age_seconds(x["started_at"], now) or 0) <= ARP_STALL_ONGOING_WINDOW_SECONDS]
        unclosed = [x for x in open_ if x not in live]
        # A restart-closed incident's ended_at is only when the new
        # controller noticed, so it counts from when it started.
        recent = [x for x in arp["incidents"] if x["ended_at"] and (_age_seconds(
            x["ended_at"] if x.get("end_seen", True) else x["started_at"], now) or 1e12)
            <= ARP_STALL_RECENT_SECONDS]
        unique = lambda rows: sorted({who(x) for x in rows})  # noqa: E731
        if live:
            out.append(_area("arp_stalls", "bad", "ongoing", "interception", "arp-stalls",
                             count=len(unique(live)), items=unique(live)))
        elif recent or unclosed:
            rows = recent + unclosed
            out.append(_area("arp_stalls", "warn", "recent" if recent else "unclosed", "interception",
                             "arp-stalls", count=len(rows), items=unique(rows)))
        else:
            out.append(_area("arp_stalls", "ok", "none", "interception", "arp-stalls"))

    report_log = view["report_log"]
    dropped_age = _age_seconds(report_log["last_dropped_at"], now)
    if not report_log["dropped"]:
        out.append(_area("report_log", "ok", "complete", "interception", "report-log"))
    elif dropped_age is not None and dropped_age <= REPORT_LOG_RECENT_SECONDS:
        out.append(_area("report_log", "warn", "dropping", "interception", "report-log",
                         count=report_log["dropped"]))
    else:
        out.append(_area("report_log", "ok", "dropped_before", "interception", "report-log",
                         count=report_log["dropped"]))

    lists = view["category_lists"]
    requested_age = _age_seconds(lists["download_requested_at"], now)
    downloading = requested_age is not None and requested_age <= CATEGORY_DOWNLOAD_WAIT_SECONDS
    if not lists["subscriptions"]:
        out.append(_area("category_lists", "off", "none", "interception", "category-lists"))
    elif lists["empty"] and downloading:
        out.append(_area("category_lists", "warn", "downloading", "interception", "category-lists",
                         count=len(lists["empty"]), items=lists["empty"]))
    elif lists["empty"]:
        out.append(_area("category_lists", "warn", "empty", "interception", "category-lists",
                         count=len(lists["empty"]), items=lists["empty"]))
    else:
        out.append(_area("category_lists", "ok", "full", "interception", "category-lists",
                         count=lists["subscriptions"]))

    nic = view["nic"]
    loss = nic.get("loss") or nic_loss(nic)
    rate = loss["rate"] or 0.0
    judged = loss["packets"] + loss["lost"] >= NIC_LOSS_MIN_PACKETS
    nic_items = [nic["interface"]] if nic.get("interface") else []
    nic_params = {"rate": format_loss_rate(rate), "basis": loss["basis"]}
    if not nic["available"]:
        out.append(_area("nic", "off", "not_reported", "host", "nic"))
    elif judged and rate >= NIC_LOSS_BAD_RATIO:
        out.append(_area("nic", "bad", "heavy_loss", "host", "nic", count=loss["lost"], items=nic_items,
                         params=nic_params))
    elif judged and rate >= NIC_LOSS_WARN_RATIO:
        out.append(_area("nic", "warn", "packets_lost", "host", "nic", count=loss["lost"], items=nic_items,
                         params=nic_params))
    elif loss["lost"]:
        out.append(_area("nic", "ok", "minor_loss", "host", "nic", count=loss["lost"], params=nic_params))
    else:
        out.append(_area("nic", "ok", "ok", "host", "nic"))
    # Only while it's on (internal #148): amber, so the sidebar says so too, since
    # it is meant for troubleshooting and switches itself off.
    live = view.get("nic_live") or {}
    if live.get("on"):
        out.append(_area("nic_live", "warn", "on", "host", "nic", count=live.get("minutes_left") or 0))

    poller = view["diagnostic_poller"]["state"]
    out.append(_area("poller", {"running": "ok", "stale": "bad"}.get(poller, "off"), poller, "host", "poller"))

    device = view["device_performance"]
    out.append(_area("device", {"ok": "ok", "not_installed": "off"}.get(device["state"], "warn"),
                     device["state"], "host", "device", count=len(device["warnings"]),
                     items=[w["message"] for w in device["warnings"]]))

    ipv6 = view["ipv6"]["state"]
    out.append(_area("ipv6", {"clear": "ok", "exposed": "bad", "not_installed": "off"}.get(ipv6, "warn"),
                     ipv6, "host", "ipv6"))

    tuning = view["host_tuning"]
    drifted = [c for c in tuning["checks"] if not c["ok"]]
    tone = ("ok" if tuning["state"] == "ok" else "off" if tuning["state"] == "not_installed"
            else "bad" if tuning["state"] == "drift" and any(c["critical"] for c in drifted) else "warn")
    out.append(_area("tuning", tone, tuning["state"], "host", "tuning", count=tuning["bad_count"],
                     items=[c["name"] for c in drifted]))

    out.append(_safety_checker_area(view["safety_checker"]))
    return out


def _summary_source(conn, *, check_reachable: bool = False) -> dict:
    """The parts of health_view() the summary reads -- not sni-router's live
    stats or the network card's chart, and Technitium's health check (a
    network call) only when asked, so /meta can ask for it every 30 s."""
    return {
        "interception": _interception_json(conn, get_runtime_row(conn)),
        "dns": _dns_json(conn, check_reachable=check_reachable),
        "interception_off": interception_off_json(conn),
        "dns_pinning": _dns_pinning_json(conn),
        "arp_stalls": _arp_stalls_json(conn),
        "report_log": _report_log_json(conn),
        "category_lists": _category_lists_json(conn),
        "nic": _nic_json(conn),
        "nic_live": NicLiveMonitor(conn).summary(),
        "diagnostic_poller": _diagnostic_poller_json(),
        "device_performance": _device_performance_json(),
        "ipv6": _ipv6_json(),
        "host_tuning": _host_tuning_json(),
        "safety_checker": SafetyChecker().status(conn),
    }


def health_counts(conn) -> dict:
    """How many parts of System > Health are red (`problems`) and amber
    (`warnings`), for the sidebar's "!"."""
    tones = [a["tone"] for a in health_summary(_summary_source(conn))]
    return {"problems": tones.count("bad"), "warnings": tones.count("warn")}


class HealthPage:
    """What the System page's Health tab asks for, for GET
    /api/v1/health?page=<name> (internal #463): it polls every 15 s (5 s with live
    monitoring on), so it asks for the overview, and for the parts of the
    other two only while one of their cards is open. Technitium is asked
    whether it answers only for the pages that show the DNS server, and
    sni-router's live stats and the network card's chart only for the page
    that shows them."""

    OVERVIEW = "overview"
    INTERCEPTION = "interception"
    HOST = "host"
    # The parts of _summary_source() each shows as they are.
    _PARTS = {
        OVERVIEW: ("interception_off",),
        INTERCEPTION: ("interception", "dns", "interception_off", "dns_pinning", "arp_stalls", "report_log",
                       "category_lists"),
        HOST: ("nic", "diagnostic_poller", "device_performance", "ipv6", "host_tuning", "safety_checker"),
    }
    NAMES = tuple(_PARTS)

    def __init__(self, conn, name: str, *, browser_host: str) -> None:
        if name not in self._PARTS:
            raise ServiceError("health.unknown_page", "Unknown Health page.", field="page")
        self._conn = conn
        self._name = name
        self._browser_host = browser_host

    def to_json(self) -> dict:
        source = _summary_source(self._conn, check_reachable=self._name != self.HOST)
        view = {part: source[part] for part in self._PARTS[self._name]}

        if self._name == self.OVERVIEW:
            view["summary"] = health_summary(source)
        elif self._name == self.INTERCEPTION:
            view.update(_interception_extras(self._conn, self._browser_host))
        elif self._name == self.HOST:
            view.update(_host_extras(self._conn))

        return view


def _interception_extras(conn, browser_host: str) -> dict:
    return {
        "stale_after_seconds": HEALTH_STALE_AFTER_SECONDS,
        "sni_router_stale_after_seconds": SNI_ROUTER_STALE_AFTER_SECONDS,
        "sni_router_extras": {
            "live_stats": sni_router_live_stats(conn),
            "stats_url": sni_router_stats_url(browser_host),
        },
    }


def _host_extras(conn) -> dict:
    return {
        "nic_live": NicLiveMonitor(conn).view(),
        "thresholds": {
            "temp_warn_margin_c": device_performance.TEMP_WARN_MARGIN_C,
            "disk_warn_percent": device_performance.DISK_WARN_PERCENT,
        },
    }


def health_view(conn, *, browser_host: str) -> dict:
    """Everything the Health pages show (classic health_page() +
    HEALTH_BODY), for GET /api/v1/health with no page, plus the Overview's
    per-part `summary`."""
    view = _summary_source(conn, check_reachable=True)
    view["summary"] = health_summary(view)
    view.update(_interception_extras(conn, browser_host))
    view.update(_host_extras(conn))
    return view


# ---- Actions (shared by the classic forms and the API) ----

def set_nic_live(conn, on: bool) -> Notice:
    """Live network-card loss monitoring on or off (internal #148)."""
    monitor = NicLiveMonitor(conn)
    return monitor.turn_on() if on else monitor.turn_off()


def set_dns_pinning_mode(conn, mode: str) -> Notice:
    """Turns DNS-pinned connections' report-only checking on or off
    (internal #134). nftables-manager picks it up within one poll interval."""
    if mode not in DNS_PINNING_MODES:
        raise ServiceError("health.dns_pinning.unknown_mode", "Unknown mode.", field="mode")
    db.set_setting(conn, "dns_pinning_mode", mode)
    if mode == "report":
        return Notice(
            "health.dns_pinning.on",
            "Report-only checking is on -- nothing is blocked. "
            "Findings appear on this page within about a minute.",
        )
    return Notice("health.dns_pinning.off", "DNS-pinned connection checking is off.")


# ---- Interception turned off from the dashboard (internal #142) ----

INTERCEPTION_OFF_DURATIONS = tuple(interception_off.DURATIONS)

_OFF_NOTICES = {
    "15m": "Filtering is off for 15 minutes.",
    "1h": "Filtering is off for an hour.",
    "until_on": "Filtering is off until you turn it back on.",
}


def interception_off_json(conn) -> dict | None:
    """The off in effect, for the Health page and every page's banner
    (/meta); None while interception is on. A stored value that can't be
    read shows as off with nothing known about it: the controller holds
    what it last applied then, and turning interception back on clears it."""
    try:
        off = interception_off.read(conn)
    except ValueError:
        return {"at": None, "until": None, "by": None, "unreadable": True}
    if off is None:
        return None
    return {"at": iso_utc(off.at), "until": iso_utc(off.until), "by": off.by or None, "unreadable": False}


def interception_off_duration(duration: str) -> str:
    if duration not in INTERCEPTION_OFF_DURATIONS:
        raise ServiceError("health.interception.unknown_duration", "Pick how long to turn filtering off for.",
                           field="duration")
    return duration


def turn_interception_off(conn, duration: str, *, client_ip: str) -> Notice:
    """The controller and nftables-manager stand down within one poll
    interval; the admin password was checked by the caller."""
    interception_off_duration(duration)
    with db.transaction(conn):
        interception_off.turn_off(conn, duration, by=admin.display_name(conn), client_ip=client_ip)
    return Notice(f"health.interception.off_{duration}", _OFF_NOTICES[duration] +
                  " Devices go back to using the router directly within a few seconds.")


def turn_interception_on(conn, *, client_ip: str) -> Notice:
    with db.transaction(conn):
        changed = interception_off.turn_on(conn, by=admin.display_name(conn), client_ip=client_ip)
    if not changed:
        return Notice("health.interception.already_on", "Filtering is already on.")
    return Notice("health.interception.on", "Filtering is back on. Devices are filtered again within a few seconds.")


def record_interception_off_refusal(conn, *, client_ip: str) -> None:
    system_events.log_event(conn, interception_off.EVENT_SOURCE, "error",
                            f"Turning interception off refused: wrong admin password from {client_ip}.")


def reset_nic_baseline(conn) -> Notice:
    """Marks a new "since" starting point for the NIC card's drop counters
    -- never touches the real kernel counters or the interface (see
    common/nic_health.py's with_baseline() docstring)."""
    status = nic_health.nic_load_status()
    if not status["available"]:
        raise ServiceError("health.nic.unavailable", "Can't reset -- no NIC currently detected to baseline.")
    baseline = {
        "interface": status["interface"],
        "rx_missed_errors": status["rx_missed_errors"],
        "rx_dropped": status["rx_dropped"],
        "set_at": db.now_iso(),
    }
    if "rx_packets" in status:
        baseline["rx_packets"] = status["rx_packets"]
    db.set_setting(conn, NIC_HEALTH_BASELINE_SETTING_KEY, json.dumps(baseline))
    return Notice("health.nic.reset", f"NIC counters reset for {status['interface']}.",
                  {"interface": status["interface"]})
