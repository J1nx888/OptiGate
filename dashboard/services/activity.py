"""The Activity page (internal #771): what happened, one row per site and person,
the sites seen most, and the totals above them. The filters, what a row
says and approving it are the Report's own (services/report.py)."""
from __future__ import annotations

import sqlite3
from dataclasses import replace

import db
from dns_report_sync import SiteKey
from services import report
from services.report import ReportFilters
from services.result import ServiceError
from services.timefmt import iso_utc

GROUP_LIMIT = 200
TIMES_LIMIT = 200
TOP_SITE_LIMIT = 20

PATH_REASON = "path_not_allowed"


def _quoted(values) -> str:
    return ", ".join(f"'{value}'" for value in sorted(values))


class SiteGroups:
    """The log's rows for one site, one person and one result, as one row:
    the newest of them, how many there are and when the last one was.

    A person is one whatever the device; without a person it is the device,
    else the address. Rows with another answer stay apart: a show, a page of
    a site, and a block with its own reason it can't be approved."""

    # A page without its query string, as the log itself compares pages.
    _PAGE = "CASE WHEN instr(path, '?') > 0 THEN substr(path, 1, instr(path, '?') - 1) ELSE path END"
    _KEY = (
        "user_id",
        "CASE WHEN user_id IS NULL THEN device_id END",
        "CASE WHEN user_id IS NULL AND device_id IS NULL THEN ip_address END",
        "domain",
        "series_id",
        "allowed",
        f"CASE WHEN reason = '{PATH_REASON}' THEN {_PAGE} END",
        f"CASE WHEN reason IN ({_quoted(report.UNAPPROVABLE_REASONS)}) THEN reason END",
    )

    def __init__(self, conn: sqlite3.Connection, f: ReportFilters) -> None:
        self._conn = conn
        self._where, self._params = f.where()

    def newest(self) -> tuple[list[dict], int]:
        """The groups seen last, newest first, and how many there are. A group's
        `key` stays the same while its newest row changes."""
        groups = self._conn.execute(
            f"SELECT json_array({', '.join(self._KEY)}) key, MAX(id) id, MAX(ts) ts, COUNT(*) times, "
            "COUNT(DISTINCT device_id) devices, "
            f"COUNT(*) OVER () total FROM access_log {self._where} GROUP BY {', '.join(self._KEY)} "
            f"ORDER BY MAX(id) DESC LIMIT {GROUP_LIMIT}",
            self._params,
        ).fetchall()
        # By id: the nightly prune can delete a row between the two reads.
        rows = {row["id"]: row for row in report.rows_by_id(self._conn, [group["id"] for group in groups])}

        return [
            {**rows[group["id"]], "key": group["key"], "ts": iso_utc(group["ts"]), "times": group["times"],
             "devices": group["devices"]}
            for group in groups if group["id"] in rows
        ], groups[0]["total"] if groups else 0

    def times(self, log_id: int | None) -> dict:
        """Each time the group of the row `log_id` happened, newest first."""
        known = self._conn.execute("SELECT 1 FROM access_log WHERE id = ?", (log_id,)).fetchone()
        if known is None:
            raise ServiceError("report.approve.not_found", "Couldn't find that log entry.", status=404)

        same = " AND ".join(f"({part}) IS (SELECT {part} FROM access_log WHERE id = ?)" for part in self._KEY)
        found = self._conn.execute(
            f"SELECT id, COUNT(*) OVER () total FROM access_log {self._where} AND {same} "
            f"ORDER BY ts DESC, id DESC LIMIT {TIMES_LIMIT}",
            [*self._params, *[log_id] * len(self._KEY)],
        ).fetchall()

        return {
            "items": report.rows_by_id(self._conn, [row["id"] for row in found]),
            "total": found[0]["total"] if found else 0,
        }


class TopSites:
    """The sites recorded most, with whose they were."""

    def __init__(self, conn: sqlite3.Connection, f: ReportFilters) -> None:
        self._conn = conn
        self._filters = f
        self._where, self._params = f.where()

    def all(self) -> list[dict]:
        sites = self._conn.execute(
            f"SELECT domain, COUNT(*) times, SUM(allowed = 0) blocked FROM access_log {self._where} "
            f"GROUP BY domain ORDER BY times DESC, domain LIMIT {TOP_SITE_LIMIT}",
            self._params,
        ).fetchall()
        who = self._who([site["domain"] for site in sites])

        return [self._site(site, who[site["domain"]]) for site in sites]

    def _site(self, site: sqlite3.Row, who: list[sqlite3.Row]) -> dict:
        may_open = site["blocked"] < site["times"] or any(self._may_have_opened(entry) for entry in who)

        return {
            **dict(site),
            "may_open": may_open,
            "who": [entry["name"] for entry in who],
            "allow": None if may_open else self._answer(who),
        }

    def _may_have_opened(self, blocked: sqlite3.Row) -> bool:
        """Whether something says a blocked site opened for the same person at
        another time in the period, in the rows the filters hide too.

        An ordinary lookup says so only where the DNS server is what blocks:
        the proxy refuses names that were looked up fine. It is logged under
        its site (SiteKey), so it can also be for another name there."""
        by_dns = blocked["reason"] in report.DNS_REASONS
        where, params = replace(self._filters, status="allowed", show_routine=by_dns).where()
        domain = blocked["domain"]
        site = SiteKey(domain).value if by_dns else domain

        return bool(self._conn.execute(
            f"SELECT EXISTS (SELECT 1 FROM access_log {where} AND username = ? AND domain IN (?, ?) AND user_id IS ? "
            "AND (user_id IS NOT NULL OR device_id IS ? AND (device_id IS NOT NULL OR ip_address IS ?)))",
            [*params, blocked["username"], domain, site,
             blocked["user_id"], blocked["device_id"], blocked["ip_address"]],
        ).fetchone()[0])

    def _who(self, domains: list[str]) -> dict[str, list[sqlite3.Row]]:
        """Each site's people, and devices without one, the busiest first,
        with the newest row of each."""
        found = self._conn.execute(
            f"WITH used AS (SELECT MAX(id) id, COUNT(*) times FROM access_log {self._where} "
            f"AND +domain IN ({', '.join('?' * len(domains))}) "  # +: the period's index, not the domain's
            "GROUP BY domain, user_id, CASE WHEN user_id IS NULL THEN device_id END, "
            "CASE WHEN user_id IS NULL AND device_id IS NULL THEN ip_address END) "
            "SELECT log.domain, log.id, log.series_id, log.reason, log.username, log.user_id, log.device_id, "
            "log.ip_address, "
            "COALESCE(users.display_name, NULLIF(devices.label, ''), devices.mac_address, log.ip_address, log.username) name "
            "FROM used JOIN access_log log ON log.id = used.id LEFT JOIN users ON users.id = log.user_id "
            "LEFT JOIN devices ON devices.id = log.device_id ORDER BY used.times DESC, log.id DESC",
            [*self._params, *domains],
        )
        who: dict[str, list[sqlite3.Row]] = {domain: [] for domain in domains}
        for row in found:
            who[row["domain"]].append(row)
        return who

    def _answer(self, who: list[sqlite3.Row]) -> dict | None:
        """The row to approve a whole blocked site from: only one person tried
        it. A show or a page is answered on its own row."""
        if len(who) != 1:
            return None
        only = who[0]
        if only["series_id"] is not None or only["reason"] in (PATH_REASON, *report.UNAPPROVABLE_REASONS):
            return None
        return next(iter(report.rows_by_id(self._conn, [only["id"]])), None)


def activity_view(conn: sqlite3.Connection, f: ReportFilters) -> dict:
    rows, total = SiteGroups(conn, f).newest()
    bars = report.activity_bars(conn, f)
    return {
        "filters": f.to_json(),
        "resolver_error": db.get_setting(conn, "cr_resolver_last_error") or None,
        "totals": report.totals(bars),
        "hidden": report.hidden_counts(conn, f),
        "retention": report.retention(f),
        "bars": bars,
        "top_sites": TopSites(conn, f).all(),
        "rows": rows,
        "row_total": total,
    }
