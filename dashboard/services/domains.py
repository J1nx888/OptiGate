"""Rules > Sites: curated per-site rules and who gets them (the internal planning notes
§2d), and one site's own page; services/sites.py lists them. Moved from dashboard.py's domain routes with the same
checks, order and wording; every rule here exists because of a real bug
(the GH numbers are in the comments)."""
from __future__ import annotations

import re
import sqlite3
from urllib.parse import parse_qsl, urlencode, urlparse

import db
import matching
from services import csvexport, patterns
from services.access import AccessLinks, AccessSelection
from services.applies_to import AppliesTo
from services.pausing import STALE_SELECTION_MESSAGE
from services.result import Notice, ServiceError, not_found

MODES = ("splice", "bump", "trusted")

_HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?)*$")


def _invalid_mode() -> ServiceError:
    return ServiceError("domains.invalid_mode", "Invalid mode.", field="mode")


def _domain_or_404(conn, domain_id):
    row = conn.execute("SELECT * FROM domains WHERE id = ?", (domain_id,)).fetchone()
    if row is None:
        raise not_found("domains.not_found", "That domain no longer exists.")
    return row


def reaches_everyone(d) -> bool:
    """Whether the site opens for everyone, whoever it names: a trusted one
    is never denied. The people it names are only spared by a category that
    lists the site (controller/dns_rules.CategoryExceptions)."""
    return bool(d["is_global"]) or d["mode"] == "trusted"


def row_json(d) -> dict:
    return {"id": d["id"], **patterns.pattern_json(d["pattern"]), "mode": d["mode"],
            "is_global": bool(d["is_global"]), "note": d["note"]}


def add_domain(conn, *, pattern: str, is_regex: bool, mode: str, note: str, access: AccessSelection) -> Notice:
    """The domain and its grants in one transaction (internal #107): a since-
    deleted user/group/device id used to leave a half-assigned domain
    behind a 500."""
    if mode not in MODES:
        raise _invalid_mode()
    stored = patterns.parse_domain_pattern(pattern, is_regex)
    duplicate = patterns.find_duplicate_pattern([r["pattern"] for r in conn.execute("SELECT pattern FROM domains")],
                                                stored)
    if duplicate is not None:
        raise ServiceError(
            "domains.add.duplicate", f"{duplicate!r} already covers this domain -- no need to add it again.",
            params={"existing": duplicate}, status=409, field="pattern",
        )
    note_value = (note or "").strip() or None
    try:
        with db.transaction(conn):
            conn.execute(
                "INSERT INTO domains (pattern, mode, kind, is_global, note, created_at) VALUES (?,?,?,?,?,?)",
                (stored, mode, "generic", int(access.is_global), note_value, db.now_iso()),
            )
            domain_id = conn.execute("SELECT id FROM domains WHERE pattern = ?", (stored,)).fetchone()["id"]
            for uid in access.user_ids:
                conn.execute("INSERT OR IGNORE INTO user_domains (user_id, domain_id) VALUES (?,?)", (uid, domain_id))
            for gid in access.group_ids:
                conn.execute("INSERT OR IGNORE INTO group_domains (group_id, domain_id) VALUES (?,?)", (gid, domain_id))
            for did in access.device_ids:
                conn.execute("INSERT OR IGNORE INTO device_domains (device_id, domain_id) VALUES (?,?)",
                             (did, domain_id))
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("domains.add.already_configured", f"{stored!r} is already configured.",
                               params={"pattern": stored}, status=409, field="pattern") from exc
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("domains.add.done", f"Added {stored}.", {"pattern": stored})


def _refuse_lent(conn, domain_id) -> None:
    """While an integration uses the site, the page's fields are the
    integration's; the parent's own rule waits aside (internal #823)."""
    row = conn.execute("SELECT own_rule FROM domains WHERE id = ?", (domain_id,)).fetchone()
    if row is not None and row["own_rule"] is not None:
        raise ServiceError(
            "domains.lent",
            "An integration is using this site. Your own rule still applies to everyone the integration isn't on "
            "for. To change your rule, turn the integration off first.",
            status=409,
        )


def _refuse_builtin(row) -> None:
    if row["kind"] == "crunchyroll":
        raise ServiceError(
            "domains.delete.crunchyroll_builtin",
            "The Crunchyroll domain is built into the show-approval feature and can't be deleted "
            "(edit its mode/paths from Manage instead).",
        )
    # The infrastructure Crunchyroll playback depends on: managed from its
    # integration page, never deleted from here.
    if row["protected"]:
        raise ServiceError(
            "domains.delete.protected",
            "This domain is required for Crunchyroll to work and can't be deleted "
            "-- see the Crunchyroll integration page.",
        )


def delete_domain(conn, domain_id) -> Notice:
    row = conn.execute("SELECT kind, protected FROM domains WHERE id = ?", (domain_id,)).fetchone()
    if row is not None:
        _refuse_builtin(row)
    conn.execute("DELETE FROM domains WHERE id = ?", (domain_id,))
    conn.commit()
    return Notice("domains.delete.done", "Domain removed.")


def bulk_delete(conn, domain_ids: set[int]) -> Notice:
    """Built-in and protected domains are skipped (and counted), never
    deleted -- they aren't even listed, but the UI is never the only guard.
    Level "error" only when nothing at all was deletable."""
    if not domain_ids:
        raise ServiceError("common.no_selection", "No domains selected.", params={"what": "domains"})
    placeholders = ",".join("?" * len(domain_ids))
    protected = {
        row["id"] for row in conn.execute(
            f"SELECT id FROM domains WHERE id IN ({placeholders}) AND (kind = 'crunchyroll' OR protected = 1)",
            tuple(domain_ids),
        )
    }
    deletable = domain_ids - protected
    if deletable:
        conn.execute(f"DELETE FROM domains WHERE id IN ({','.join('?' * len(deletable))})", tuple(deletable))
        conn.commit()
    n, s = len(deletable), len(protected)
    text = f"Deleted {n} domain{'s' if n != 1 else ''}."
    if protected:
        text += f" Skipped {s} domain{'s' if s != 1 else ''} required for Crunchyroll to work (can't be deleted)."
    if not protected:
        return Notice("domains.bulk_delete.done", text, {"count": n})
    return Notice("domains.bulk_delete.skipped", text, {"count": n, "skipped": s},
                  level="error" if not deletable else "success")


DOMAIN_ACCESS = AccessLinks("domains", "domain_id", "user_domains", "group_domains", "device_domains")


def replace_domain_access(conn, domain_id, access: AccessSelection) -> None:
    """Replaces one domain's whole grant (Everyone + users + groups +
    devices) with exactly `access`: granting and revoking are the same
    action. No commit, so a bulk caller can make one transaction."""
    _refuse_lent(conn, domain_id)
    DOMAIN_ACCESS.replace(conn, domain_id, access)


def update_access(conn, domain_id, access: AccessSelection) -> Notice:
    try:
        with db.transaction(conn):
            replace_domain_access(conn, domain_id, access)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("domains.access.done", "Access updated.")


def bulk_update_access(conn, domain_ids: set[int], access: AccessSelection) -> Notice:
    """The same grant for every checked domain, in one transaction."""
    if not domain_ids:
        raise ServiceError("common.no_selection", "No domains selected.", params={"what": "domains"})
    try:
        with db.transaction(conn):
            for domain_id in domain_ids:
                replace_domain_access(conn, domain_id, access)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    n = len(domain_ids)
    return Notice("domains.bulk_access.done", f"Access updated for {n} domain{'s' if n != 1 else ''}.", {"count": n})


def export_csv(conn) -> str:
    """Every listed domain (protected ones excluded, as on the page)."""
    rows = conn.execute("SELECT * FROM domains WHERE protected = 0 ORDER BY is_global DESC, pattern").fetchall()
    applies_to = AppliesTo(conn, DOMAIN_ACCESS, reaches_everyone)
    return csvexport.csv_response_text(
        ["Pattern", "Mode", "Access", "Note"],
        [[d["pattern"], d["mode"], applies_to.text(d), d["note"] or ""]
         for d in rows],
    )


def _bad_url(field: str) -> ServiceError:
    return ServiceError("domains.approve_page.bad_url", "That doesn't look like a valid URL.", field=field)


def approve_page(conn, user_id, url: str, *, new_rule: bool = False) -> Notice:
    """Approve one specific page for one person: the domain (created in bump
    mode if new), a page rule from the URL, and the user's grant -- instead
    of three separate steps on two pages.

    A new domain blocks the whole site for everyone else, so it is created
    only for `new_rule`, which the page sends once a parent said yes to that;
    a site that got a rule by then is left as it is."""
    if not user_id:
        raise ServiceError(
            "domains.approve_page.no_user",
            "One page is allowed for one child. In Rules > Sites, choose the child first.",
        )
    user = conn.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise not_found("users.not_found", "That child no longer exists.")
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    try:
        parsed = urlparse(url)
    except ValueError:
        raise _bad_url("url") from None
    # urlparse is lenient about what it calls a hostname, so check it too.
    hostname = parsed.hostname
    if not hostname or not _HOSTNAME_RE.match(hostname):
        raise _bad_url("url")
    path = parsed.path or "/"
    # Keep the query when there is one (internal #73): approving /watch?v=<id>
    # used to store `^/watch`, opening every video. No trailing anchor, so
    # later parameters (&t=30) still match; tracking parameters are dropped
    # first, so `/comics/x?ref=1` still approves the comic and below.
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
         if not (k.startswith("utm_") or k in patterns.TRACKING_QUERY_KEYS)]
    )
    if query:
        page_pattern = "^" + re.escape(f"{path}?{query}")
        page_label = f"{path}?{query}"
    else:
        page_pattern = patterns.path_to_pattern(path)
        page_label = path

    # One transaction: a new site row without its page rule and approval
    # would leave a bump site nobody may open (internal #463).
    with db.transaction(conn):
        domain = matching.find_domain(conn, hostname)
        if domain is None and not new_rule:
            name = user["display_name"]
            raise ServiceError(
                "domains.approve_page.no_rule",
                f"{hostname} has no rule yet. A new one blocks the whole site for everyone but {name}, so nothing "
                "was changed.",
                params={"host": hostname, "name": name}, status=409,
            )
        if domain is not None and new_rule:
            raise ServiceError(
                "domains.approve_page.has_rule",
                f"{hostname} got a rule of its own in the meantime, so nothing was changed. Try again to add the "
                "page to it.",
                params={"host": hostname}, status=409,
            )
        if domain is not None:
            _refuse_lent(conn, domain["id"])
        if domain is None:
            # Stored like every other domain form stores a host, so a later add
            # of the same site is recognized as a duplicate.
            domain_pattern = patterns.pattern_for_host(hostname)
            conn.execute(
                "INSERT INTO domains (pattern, mode, kind, is_global, note, created_at) "
                "VALUES (?, 'bump', 'generic', 0, 'Added via the paste-a-URL shortcut', ?)",
                (domain_pattern, db.now_iso()),
            )
            domain = conn.execute("SELECT * FROM domains WHERE pattern = ?", (domain_pattern,)).fetchone()
        elif domain["mode"] != "bump":
            raise ServiceError(
                "domains.approve_page.wrong_mode",
                f"{hostname} is already configured, but in {domain['mode']} mode -- a page-level "
                f"rule needs bump mode. Switch it from Manage first, then try again.",
                params={"host": hostname, "mode": domain["mode"]},
            )
        conn.execute("INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
                     (domain["id"], page_pattern))
        conn.execute("INSERT OR IGNORE INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user_id, domain["id"]))
    return Notice(
        "domains.approve_page.done",
        f"Approved {hostname}{page_label} for this user. Page rules belong to the site, so anyone "
        f"else already allowed on {hostname} can open this page too.",
        {"host": hostname, "page": page_label},
    )


def domain_detail(conn, domain_id) -> dict:
    d = _domain_or_404(conn, domain_id)
    ids = {
        table: sorted(r[0] for r in conn.execute(f"SELECT {column} FROM {table} WHERE domain_id = ?", (domain_id,)))
        for table, column in (("user_domains", "user_id"), ("group_domains", "group_id"),
                              ("device_domains", "device_id"))
    }
    return {
        "domain": {**row_json(d), "kind": d["kind"], "protected": bool(d["protected"])},
        "access": {"is_global": bool(d["is_global"]), "user_ids": ids["user_domains"],
                   "group_ids": ids["group_domains"], "device_ids": ids["device_domains"]},
        "paths": [{"id": p["id"], "pattern": p["pattern"]} for p in conn.execute(
            "SELECT id, pattern FROM domain_paths WHERE domain_id = ? ORDER BY pattern", (domain_id,))],
    }


def update_domain(conn, domain_id, mode: str, note: str) -> Notice:
    if mode not in MODES:
        # A bad value used to hit the CHECK constraint as a 500 (internal #107).
        raise _invalid_mode()
    _refuse_lent(conn, domain_id)
    conn.execute("UPDATE domains SET mode = ?, note = ? WHERE id = ?",
                 (mode, (note or "").strip() or None, domain_id))
    conn.commit()
    return Notice("domains.update.done", "Saved.")


def add_path(conn, domain_id, raw: str) -> Notice:
    """A pasted path or URL, never hand-written regex: converted the way the
    suggested-from-a-blocked-request flow does (path_to_pattern)."""
    raw = (raw or "").strip()
    if not raw:
        raise ServiceError("domains.paths.required", "A path or URL is required.", field="path")
    if len(raw) > 500:
        raise ServiceError("domains.paths.too_long", "That's too long (500 characters max).", field="path")
    try:
        pattern = patterns.path_to_pattern(patterns.extract_path(raw))
    except ValueError:
        raise _bad_url("path") from None
    domain = _domain_or_404(conn, domain_id)
    if domain["kind"] != "crunchyroll":  # Crunchyroll's own page rules are edited here while it is on.
        _refuse_lent(conn, domain_id)
    if domain["mode"] != "bump":
        # Only bump mode ever sees a path (internal #107).
        raise ServiceError("domains.paths.not_bump",
                           "Page rules only apply to bump-mode domains -- switch the mode first.", field="path")
    conn.execute("INSERT OR IGNORE INTO domain_paths (domain_id, pattern) VALUES (?,?)", (domain_id, pattern))
    conn.commit()
    return Notice("domains.paths.add.done", "Path added.", {"pattern": pattern})


def delete_path(conn, path_id) -> tuple[Notice, int]:
    """The notice and the path's domain id (the classic page redirects
    there)."""
    row = conn.execute("SELECT domain_id FROM domain_paths WHERE id = ?", (path_id,)).fetchone()
    if row is None:
        raise not_found("domains.paths.not_found", "That path no longer exists.")
    conn.execute("DELETE FROM domain_paths WHERE id = ?", (path_id,))
    conn.commit()
    return Notice("domains.paths.delete.done", "Path removed."), row["domain_id"]
