"""The Users area: kid accounts (captive-portal logins), their approved
Crunchyroll shows and the per-user detail page (the internal planning notes). Moved from
dashboard.py's users routes with the same checks and wording."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import auth
import cr_api
import db
import integration_registry
import integration_switch
import schedule_coverage
import schedule_eval
from integration_news import IntegrationNews
from services import csvexport
from services.integration_audience import PersonApprovals
from services.pagination import PageInfo
from services.patterns import pattern_json
from services.result import Notice, ServiceError, not_found
from services.schedule_reach import Target, blocking
from services.schedules import coverage_json
from services.timefmt import iso_utc

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]+")

# What the "N assigned" link's user filter on /domains actually shows:
# explicit assignments plus every global domain, excluding protected=1
# infrastructure domains (those live on the Crunchyroll integration page,
# so counting them would promise more rows than clicking through shows).
DOMAIN_COUNT_SQL = (
    "SELECT COUNT(*) c FROM domains d "
    "LEFT JOIN user_domains ud ON ud.domain_id = d.id AND ud.user_id = ? "
    "WHERE (d.is_global = 1 AND d.protected = 0) OR ud.user_id IS NOT NULL"
)

SHOW_COUNT_SQL = "SELECT COUNT(*) c FROM user_shows WHERE user_id = ?"

# Who has which show, for a child's own removals and the parent's
# "Nobody is watching these" card (internal #226).
SHOW_APPROVALS = PersonApprovals(
    integration_registry.CRUNCHYROLL, "show",
    "SELECT user_id, series_id AS target_id, series_name AS title FROM user_shows",
)


def _duplicate(username: str) -> ServiceError:
    return ServiceError(
        "users.add.duplicate", f"Username {username!r} already exists.",
        params={"username": username}, status=409, field="username",
    )


def require_user(conn, user_id: int) -> None:
    """404 for an unknown id, for the API's per-user actions (the legacy
    routes ran the UPDATE/DELETE anyway and reported success)."""
    if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
        raise not_found("users.not_found", "That user no longer exists.")


def list_users(conn) -> list[dict]:
    """The Users list, with the same counts the legacy page showed."""
    out = []
    for u in conn.execute("SELECT id, username, display_name, paused_at FROM users ORDER BY username"):
        out.append({
            "id": u["id"], "username": u["username"], "display_name": u["display_name"],
            "paused_at": iso_utc(u["paused_at"]),
            "domain_count": conn.execute(DOMAIN_COUNT_SQL, (u["id"],)).fetchone()["c"],
            "show_count": conn.execute(SHOW_COUNT_SQL, (u["id"],)).fetchone()["c"],
        })
    return out


def cert_banner_dismissed(conn) -> bool:
    return bool(db.get_setting(conn, "cert_banner_dismissed", ""))


def dismiss_cert_banner(conn) -> Notice:
    db.set_setting(conn, "cert_banner_dismissed", "1")
    conn.commit()
    return Notice("users.cert_banner.dismissed", "Dismissed -- find the CA certificate under Settings from now on.")


def add_user(conn, username: str, display_name: str, password: str) -> Notice:
    """Adds a kid account (captive-portal login)."""
    username = username.strip()
    display_name = display_name.strip() or username
    if not username or not password:
        raise ServiceError(
            "users.add.required", "Username and password are required.",
            field="username" if not username else "password",
        )
    if not USERNAME_RE.fullmatch(username):
        raise ServiceError(
            "users.add.invalid_username", "Username can only contain letters, numbers, _ . -",
            field="username",
        )
    # Case-insensitive, because the captive-portal login matches usernames
    # case-insensitively while the UNIQUE constraint doesn't -- otherwise
    # "alex" and "Alex" could both exist and a bare "alex" login would be
    # ambiguous.
    if conn.execute(
        "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
    ).fetchone() is not None:
        raise _duplicate(username)
    try:
        conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
            (username, display_name, auth.hash_password(password), db.now_iso()),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise _duplicate(username) from exc
        raise
    return Notice("users.add.done", f"Added user {username}.", {"username": username})


def delete_user(conn, user_id) -> Notice:
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    return Notice("users.delete.done", "User deleted.")


def bulk_delete_users(conn, user_ids: set[int]) -> Notice:
    if not user_ids:
        raise ServiceError("common.no_selection", "No users selected.", params={"what": "users"})
    placeholders = ",".join("?" * len(user_ids))
    conn.execute(f"DELETE FROM users WHERE id IN ({placeholders})", tuple(user_ids))
    conn.commit()
    n = len(user_ids)
    return Notice("users.bulk_delete.done", f"Deleted {n} user{'s' if n != 1 else ''}.", {"count": n})


def export_csv(conn) -> str:
    """Every user, not gated by selection (same role as the Devices export)."""
    rows = []
    for u in conn.execute("SELECT * FROM users ORDER BY username").fetchall():
        rows.append([
            u["username"], u["display_name"],
            conn.execute(DOMAIN_COUNT_SQL, (u["id"],)).fetchone()["c"],
            conn.execute(SHOW_COUNT_SQL, (u["id"],)).fetchone()["c"],
        ])
    return csvexport.csv_response_text(["Username", "Display name", "Sites assigned", "Shows approved"], rows)


def reset_password(conn, user_id, password: str) -> Notice:
    if not password:
        raise ServiceError("users.password.required", "Password is required.", field="password")
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(password), user_id))
    conn.commit()
    return Notice("users.password.done", "Password updated.")


# ---- Crunchyroll shows ----

SERIES_URL_RE = re.compile(
    r"^https?://www\.crunchyroll\.com/series/([A-Za-z0-9]+)(?:/([^/?#]+))?",
    re.IGNORECASE,
)


def parse_series_url(url: str) -> tuple[str | None, str]:
    """Returns (series_id, name) on success, or (None, error message)."""
    url = (url or "").strip()
    match = SERIES_URL_RE.match(url)
    if not match:
        return None, (
            "That doesn't look like a Crunchyroll series URL. Expected "
            "something like https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney"
        )
    series_id = match.group(1).upper()
    slug = match.group(2) or ""
    name = " ".join(w.capitalize() for w in slug.split("-") if w) or series_id
    return series_id, name


def resolve_series(conn, *, existing_series_id: str, url: str, name: str) -> tuple[str, str]:
    """(series_id, series_name) or ServiceError. A show picked from those
    already approved for someone wins over a URL (no parsing or title
    lookup needed); a URL's title is the name override, else Crunchyroll's,
    else the URL slug. Never raises for an unreachable cr_api."""
    existing_series_id = (existing_series_id or "").strip()
    if existing_series_id:
        row = conn.execute(
            "SELECT series_name FROM user_shows WHERE series_id = ? LIMIT 1", (existing_series_id,)
        ).fetchone()
        if row is None:
            raise ServiceError("shows.not_on_record", "That show is no longer on record.", field="existing_series_id")
        return existing_series_id, row["series_name"]
    series_id, suggested = parse_series_url(url)
    if series_id is None:
        raise ServiceError("shows.bad_url", suggested, field="url")
    return series_id, ((name or "").strip() or cr_api.series_title(series_id) or suggested)


def grant_show(conn, user_ids, series_id: str, series_name: str, *, tell=None) -> None:
    """Approve a show for each of `user_ids`, and tell the people who did
    not have it yet (internal #224). `tell` narrows who is told: approving for
    everyone tells only the people switched on right now. Every write to
    user_shows that grants a show goes through here."""
    had = {row[0] for row in conn.execute("SELECT user_id FROM user_shows WHERE series_id = ?", (series_id,))}

    conn.executemany(
        "INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?,?,?) "
        "ON CONFLICT(user_id, series_id) DO UPDATE SET series_name = excluded.series_name",
        [(user_id, series_id, series_name) for user_id in user_ids],
    )

    newly = set(user_ids) - had

    if tell is not None:
        newly &= set(tell)

    IntegrationNews.record(conn, integration_registry.CRUNCHYROLL, newly, "show", series_id, series_name)


def approve_show(conn, user_id, *, existing_series_id: str = "", url: str = "", name: str = "") -> Notice:
    series_id, series_name = resolve_series(conn, existing_series_id=existing_series_id, url=url, name=name)
    grant_show(conn, [user_id], series_id, series_name)
    # Approving a show for someone means managing them (internal #172): without
    # this, the approval would do nothing for a person who is switched off.
    integration_switch.set_person(conn, integration_registry.CRUNCHYROLL, user_id, True)
    conn.commit()
    return Notice("shows.approve.done", f"Approved {series_name}.", {"name": series_name})


def remove_show(conn, user_id, series_id: str) -> Notice:
    conn.execute("DELETE FROM user_shows WHERE user_id = ? AND series_id = ?", (user_id, series_id))
    conn.commit()
    return Notice("shows.remove.done", "Removed.")


# ---- Detail page ----

def global_domains(conn) -> list:
    """Every is_global=1, non-protected domain (the "Global sites" card on
    the user and group pages; protected ones are excluded for the same
    reason as DOMAIN_COUNT_SQL). (Was dashboard._global_domains.)"""
    return conn.execute(
        "SELECT pattern, mode, note FROM domains WHERE is_global = 1 AND protected = 0 ORDER BY pattern"
    ).fetchall()


def user_detail(conn, user_id: int, *, now_utc: datetime, household_tz: str) -> dict:
    u = conn.execute("SELECT id, username, display_name, paused_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if u is None:
        raise not_found("users.not_found", "That user no longer exists.")
    # Ignored devices can't be paused (BYPASS outranks QUARANTINE), so they
    # don't count as pausable; the Devices card below still lists them.
    pausable = conn.execute(
        "SELECT quarantined_at FROM devices WHERE user_id = ? AND ignored = 0", (user_id,)
    ).fetchall()
    override = conn.execute(
        "SELECT so.id, so.expires_at, s.name AS schedule_name FROM schedule_overrides so "
        "JOIN schedules s ON s.id = so.schedule_id WHERE so.user_id = ? AND so.expires_at > ?",
        (user_id, db.now_iso()),
    ).fetchone()
    blocked = blocking(conn, Target.person(conn, user_id), now_utc)
    return {
        "user": {"id": u["id"], "username": u["username"], "display_name": u["display_name"],
                 "paused_at": iso_utc(u["paused_at"])},
        "active_schedules": [
            {"id": s["id"], "name": s["name"], "lockout_all": bool(s["lockout_all"])}
            for s in schedule_eval.active_schedules_for_target(conn, now_utc, user_id=user_id)
        ],
        # Every schedule that reaches them, and every category blocked
        # for them and through what (internal #256).
        "schedules": blocked["schedules"],
        "blocked_categories": blocked["rows"],
        "schedule_gaps": coverage_json(schedule_coverage.with_gaps(conn, household_tz, now_utc, user_id=user_id)),
        "active_override": None if override is None else {
            "id": override["id"], "schedule_name": override["schedule_name"],
            "expires_at": iso_utc(override["expires_at"]),
        },
        # Only schedules that already target this user (globally or
        # explicitly) -- anything else would just bounce back with
        # overrides.not_assigned.
        "override_schedules": [
            {"id": s["id"], "name": s["name"]} for s in conn.execute(
                "SELECT s.id, s.name FROM schedules s WHERE s.is_global = 1 OR EXISTS ("
                "SELECT 1 FROM schedule_users su WHERE su.schedule_id = s.id AND su.user_id = ?) ORDER BY s.name",
                (user_id,),
            )
        ],
        "pause": {"pausable_device_count": len(pausable),
                  "paused_device_count": sum(1 for r in pausable if r["quarantined_at"])},
        "devices": [
            {"id": d["id"], "mac_address": d["mac_address"], "label": d["label"],
             "ignored": bool(d["ignored"]), "paused": bool(d["quarantined_at"])}
            for d in conn.execute(
                "SELECT id, mac_address, label, ignored, quarantined_at FROM devices WHERE user_id = ? "
                "ORDER BY label IS NULL, label, mac_address", (user_id,),
            )
        ],
        "global_domains": [
            {**pattern_json(d["pattern"]), "mode": d["mode"], "note": d["note"]} for d in global_domains(conn)
        ],
        "shows": [
            {"series_id": r["series_id"], "series_name": r["series_name"]} for r in conn.execute(
                "SELECT series_id, series_name FROM user_shows WHERE user_id = ? ORDER BY series_name", (user_id,)
            )
        ],
        # Shows approved for someone else that this user doesn't have yet
        # (the classic page's `user_id != ?` still offered a show both had).
        "other_approved_shows": [
            {"series_id": r["series_id"], "series_name": r["series_name"]} for r in conn.execute(
                "SELECT DISTINCT series_id, series_name FROM user_shows WHERE series_id NOT IN ("
                "SELECT series_id FROM user_shows WHERE user_id = ?) ORDER BY series_name",
                (user_id,),
            )
        ],
    }


def assigned_domains_page(conn, user_id: int, page: int, per_page: int) -> tuple[list[dict], PageInfo]:
    total = conn.execute("SELECT COUNT(*) c FROM user_domains WHERE user_id = ?", (user_id,)).fetchone()["c"]
    info = PageInfo.clamp(page, per_page, total)
    rows = conn.execute(
        "SELECT d.pattern, d.mode FROM domains d JOIN user_domains ud ON ud.domain_id = d.id "
        "WHERE ud.user_id = ? ORDER BY d.pattern LIMIT ? OFFSET ?",
        (user_id, info.per_page, info.offset),
    ).fetchall()
    return [{**pattern_json(r["pattern"]), "mode": r["mode"]} for r in rows], info
