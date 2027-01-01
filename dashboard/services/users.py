"""The children: their accounts (captive-portal logins), their approved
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
from services import csvexport, pausing, youtube
from services.child_now import ChildCards, ChildDevices
from services.integration_audience import PersonApprovals
from services.left_devices import LeftDevices
from services.dns_apply import apply_note
from services.result import Notice, ServiceError, chain, not_found
from services.schedule_reach import Target, blocking
from services.schedules import coverage_json
from services.timefmt import iso_utc

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]+")

# As many as the Rules page's Sites list shows for the child: explicit assignments plus every global domain, excluding protected=1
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
        "users.add.duplicate", f"The sign-in name {username} is already taken. Choose another one.",
        params={"username": username}, status=409, field="username",
    )


def require_user(conn, user_id: int) -> None:
    """404 for an unknown id, for the API's per-user actions (the legacy
    routes ran the UPDATE/DELETE anyway and reported success)."""
    if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
        raise not_found("users.not_found", "That child no longer exists.")


def add_user(conn, username: str, display_name: str, password: str) -> Notice:
    """Adds a kid account (captive-portal login)."""
    username = username.strip()
    display_name = display_name.strip() or username
    if not username or not password:
        raise ServiceError(
            "users.add.required", "Type a sign-in name and a password.",
            field="username" if not username else "password",
        )
    if not USERNAME_RE.fullmatch(username):
        raise ServiceError(
            "users.add.invalid_username", "A sign-in name can only have letters, numbers and _ . -",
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
    return Notice("users.add.done", f"Added {display_name}.", {"name": display_name})


def delete_user(conn, user_id) -> Notice:
    """Their devices stay. The child's own pause ends, since no child is left
    to resume; a device paused on its own, or with the whole house, stays so."""
    with db.transaction(conn):
        child = conn.execute("SELECT paused_at FROM users WHERE id = ?", (user_id,)).fetchone()
        if child is not None and child["paused_at"]:
            pausing.resume_user(conn, user_id)
        left = LeftDevices(conn, "user_id", user_id)
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return chain(Notice("users.delete.done", "The child is deleted."), left.notices())


def export_csv(conn) -> str:
    """Every child, for a spreadsheet."""
    rows = []
    for u in conn.execute("SELECT * FROM users ORDER BY username").fetchall():
        rows.append([
            u["username"], u["display_name"],
            conn.execute(DOMAIN_COUNT_SQL, (u["id"],)).fetchone()["c"],
            conn.execute(SHOW_COUNT_SQL, (u["id"],)).fetchone()["c"],
        ])
    return csvexport.csv_response_text(["Sign-in name", "Name", "Sites assigned", "Shows approved"], rows)


def reset_password(conn, user_id, password: str) -> Notice:
    if not password:
        raise ServiceError("users.password.required", "Password is required.", field="password")
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(password), user_id))
    conn.commit()
    return Notice("users.password.done", "Password updated.")


# ---- SafeSearch ----

SAFESEARCH_CHOICES = ("inherit", "on", "off")


def set_safesearch(conn, user_id: int, value: str) -> Notice:
    """This person's SafeSearch: 'inherit' follows the household switch, 'on' and 'off' override it
    on their devices. It reaches DNS with the controller's next policy cycle, hence the apply note."""
    if value not in SAFESEARCH_CHOICES:
        raise ServiceError("users.safesearch.bad_value", "Choose Inherit, Always on or Always off.",
                           field="safesearch")
    conn.execute("UPDATE users SET safesearch = ? WHERE id = ?", (None if value == "inherit" else value, user_id))
    conn.commit()
    return chain(Notice("users.safesearch.saved", "SafeSearch setting saved."), [apply_note(conn)])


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
    with db.transaction(conn):
        grant_show(conn, [user_id], series_id, series_name)
        # Approving a show for someone means managing them (internal #172): without
        # this, the approval would do nothing for a person who is switched off.
        integration_switch.set_person(conn, integration_registry.CRUNCHYROLL, user_id, True)
    return Notice("shows.approve.done", f"Approved {series_name}.", {"name": series_name})


def remove_show(conn, user_id, series_id: str) -> Notice:
    conn.execute("DELETE FROM user_shows WHERE user_id = ? AND series_id = ?", (user_id, series_id))
    conn.commit()
    return Notice("shows.remove.done", "Removed.")


# ---- Detail page ----

def user_detail(conn, user_id: int, *, now_utc: datetime, household_tz: str) -> dict:
    u = conn.execute(
        "SELECT id, username, display_name, safesearch, dns_pin_enforce FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if u is None:
        raise not_found("users.not_found", "That child no longer exists.")
    override = conn.execute(
        "SELECT so.id, so.expires_at, s.name AS schedule_name FROM schedule_overrides so "
        "JOIN schedules s ON s.id = so.schedule_id WHERE so.user_id = ? AND so.expires_at > ?",
        (user_id, db.now_iso()),
    ).fetchone()
    blocked = blocking(conn, Target.person(conn, user_id), now_utc)
    return {
        "user": {"id": u["id"], "username": u["username"], "display_name": u["display_name"]},
        "now": ChildCards(conn, now_utc).one(user_id),
        "active_schedules": [
            {"id": s["id"], "name": s["name"], "lockout_all": bool(s["lockout_all"])}
            for s in schedule_eval.active_schedules_for_target(conn, now_utc, user_id=user_id)
        ],
        # Every schedule that reaches them, and every category blocked
        # for them and through what (internal #256).
        "schedules": blocked["schedules"],
        "blocked_categories": blocked["rows"],
        "holiday": blocked["holiday"],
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
        # "inherit" follows household_enabled; the page shows which way that currently goes.
        "safesearch": {
            "choice": u["safesearch"] or "inherit",
            "household_enabled": db.get_setting(conn, "safesearch_enabled", "0") == "1",
        },
        # DNS-pinned connections' blocking on every device of theirs (internal #134 phase 2).
        "dns_pin_enforce": bool(u["dns_pin_enforce"]),
        "dns_pinning_checking": db.get_setting(conn, "dns_pinning_mode", "off") == "report",
        "devices": ChildDevices(conn, now_utc).of(user_id),
        "shows": [
            {"series_id": r["series_id"], "series_name": r["series_name"]} for r in conn.execute(
                "SELECT series_id, series_name FROM user_shows WHERE user_id = ? ORDER BY series_name", (user_id,)
            )
        ],
        # Their YouTube channels and whose live streams are on for them
        # (internal #310); None while YouTube isn't on for them.
        "youtube_live": youtube.person_live(conn, user_id),
        "youtube_search": youtube.person_search(conn, user_id),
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
