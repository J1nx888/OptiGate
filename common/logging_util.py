#!/usr/bin/env python3
"""Access-log writer, shared by the SNI and HTTP-layer authz helpers.

Dedupes: the same (username, domain, allowed, series_id, path) combination
is only logged once per DEDUPE_WINDOW_SECONDS, so one browsing session
doesn't produce dozens of near-identical rows (repeated TLS connections,
page assets, polling requests, etc). The reporting page stays readable, and
"who accessed what and when" still reflects genuinely new activity.

`path` is compared with its query string stripped: two requests to
the same page that only differ by a cache-busting or session query
parameter count as the same dedupe entry, but two genuinely different
pages on the same domain each get their own row. This also means a
path-less entry (e.g. the SNI layer, which never has a path since
nothing is decrypted there) and a later path-bearing entry for what's
otherwise the same event are different keys too, so a richer entry is
never hidden behind an earlier, less informative one for the same
window.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
import sqlite3

from db import iso_secs_ago, now_iso

log = logging.getLogger("logging_util")

DEDUPE_WINDOW_SECONDS = 5 * 60


def log_access(conn: sqlite3.Connection, **fields) -> None:
    """Writes one access_log row; see write_access() for the fields and
    dedupe rules. For callers that log on their own connection (the
    dashboard); on a lock error the row is dropped with a warning. The
    Squid helpers do not call this: they answer first and queue their
    rows (common/access_log_writer.py, internal #166)."""
    try:
        write_access(conn, **fields)
    except sqlite3.OperationalError as exc:
        log.warning("access_log row for %s dropped: %s", fields.get("domain"), exc)


def write_access(
    conn: sqlite3.Connection,
    *,
    user_id: int | None,
    username: str,
    domain: str,
    path: str | None,
    allowed: bool,
    reason: str,
    series_id: str | None = None,
    series_name: str | None = None,
    device_id: int | None = None,
    ip_address: str | None = None,
    block_source: str | None = None,
    ts: str | None = None,
) -> None:
    """device_id: which `devices` row made this request, when known --
    lets the Report page filter/act on a row by device or group even when
    it has no user_id at all (a group- or device-assigned identity, see
    common/matching.py's device_domain_reason()). Deliberately NOT part of
    the dedupe key below -- two devices sharing one username (possible:
    a device-only identity's username is its label, and labels aren't
    unique, so two same-labelled devices dedupe into one row) or a
    device's IP moving between requests within
    the dedupe window should still collapse the same way it always has;
    device_id is purely a stored column on whichever row wins the dedupe
    check, not a new dimension of "is this a new event".

    ip_address: the raw source IP, independent of whether device_id
    resolved to anything -- gives an admin something to track down a
    genuinely never-seen device by. Optional and defaults to None so
    callers that don't have it keep working unchanged. Same "descriptive
    metadata on the row, not a new dedupe dimension" treatment as
    device_id -- a device's IP moving between requests within the dedupe
    window still collapses the same way it always has.

    block_source: human-readable name of whichever AdGuard-side list
    caused a dns_category_deny/dns_native_filter_deny row (see
    dashboard/adguard_report_sync.py) -- same "descriptive metadata, not
    a dedupe dimension" treatment as device_id/ip_address above.
    """
    # The dedupe window is centred on the row's own time: a back-filled
    # row carries its real (past) time (internal #123), and comparing that with
    # "now" would never find the rows it should collapse into.
    if ts:
        base = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
        window = timedelta(seconds=DEDUPE_WINDOW_SECONDS)
        cutoff_iso = (base - window).strftime("%Y-%m-%dT%H:%M:%SZ")
        upper_iso = (base + window).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        cutoff_iso = iso_secs_ago(DEDUPE_WINDOW_SECONDS)
        upper_iso = "9999"
    # series_id is part of the dedupe key (SQLite's `IS` is null-safe, so two
    # NULLs still match) so two different blocked shows on the same domain
    # each get their own row instead of collapsing into one. `path` is
    # compared query-string-stripped, computed in SQL for the stored value
    # (instr/substr are built into SQLite) and in Python for the incoming
    # one, so both sides normalize the same way.
    normalized_path = path.split("?", 1)[0] if path is not None else None
    recent = conn.execute(
        "SELECT 1 FROM access_log "
        "WHERE username = ? AND domain = ? AND allowed = ? AND ts >= ? AND ts <= ? "
        "AND series_id IS ? "
        "AND (CASE WHEN instr(path, '?') > 0 THEN substr(path, 1, instr(path, '?') - 1) ELSE path END) IS ? "
        "LIMIT 1",
        (username, domain, 1 if allowed else 0, cutoff_iso, upper_iso, series_id, normalized_path),
    ).fetchone()
    if recent is not None:
        return
    conn.execute(
        "INSERT INTO access_log "
        "(ts, user_id, username, domain, path, series_id, series_name, allowed, reason, device_id, ip_address, block_source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ts or now_iso(),  # a back-filled row keeps its real time (internal #123)
            user_id,
            username,
            domain,
            path,
            series_id,
            series_name,
            1 if allowed else 0,
            reason,
            device_id,
            ip_address,
            block_source,
        ),
    )
