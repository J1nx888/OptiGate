"""The Categories pages: block lists, their subscriptions and who they block
(the internal planning notes). Moved from dashboard.py's category routes with the same
checks, order and wording; dashboard.py keeps the old names as aliases."""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from urllib.parse import urlparse

import category_catalog_sync
import category_fetch
import db
import matching
import system_events
from category_list_store import CategoryListStore
from fetch_target import FetchTarget
from service_catalog import CatalogService, ServiceCatalogStore
from services.admin import display_name as admin_name
from services import csvexport, patterns
from services.access import AccessSelection
from services.always_blocked import CATEGORY_ACCESS
from services.applies_to import AppliesTo
from services.dns_apply import apply_note
from services.pagination import PageInfo
from services.pausing import STALE_SELECTION_MESSAGE
from services.result import Notice, ServiceError, chain, not_found
from services.schedule_reach import schedules_with_category
from services.schedules import SCHEDULE_ACCESS
from services.service_overlap import ServiceOverlap


def _plural(n: int) -> str:
    return f"categor{'y' if n == 1 else 'ies'}"


def category_or_404(conn, category_id):
    row = conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()
    if row is None:
        raise not_found("categories.not_found", "That category no longer exists.")
    return row


def _refuse_service_entries(category) -> None:
    """A blocked service's category follows the catalog (common/service_categories.py, the only writer of its
    rows): a hand-added row would outlive turning the service off and keep blocking."""
    if category["service_id"] is not None:
        raise ServiceError("categories.service_managed",
                           "This category follows its blocked service; its domains can't be edited.", status=409)


def service_json(conn, category, entry_count: int) -> dict:
    """A service category's service, from the stored catalog: `listed` is false once the catalog drops it (its
    category keeps its last entries, and its name stands for the service's)."""
    service = ServiceCatalogStore(conn).service(category["service_id"])
    if service is None:
        return {"id": category["service_id"], "name": category["name"], "group": None, "listed": False,
                "entry_count": entry_count, "skipped": []}
    return catalog_service_json(service)


def service_entries(conn, category, service: CatalogService | None) -> list[str]:
    """The domains a service blocks when on: the stored catalog's, or its category's last ones once dropped."""
    if service is not None:
        return service.entries()
    return [row["pattern"] for row in conn.execute(
        "SELECT pattern FROM category_domains WHERE category_id = ?", (category["id"],))]


def _service_detail(conn, category, entry_count: int) -> dict:
    """service_json() plus the other categories that also block the service's domains."""
    service = ServiceCatalogStore(conn).service(category["service_id"])
    entries = {category["service_id"]: service_entries(conn, category, service)}
    overlap = ServiceOverlap(conn).covering(entries, {category["service_id"]: category["id"]})
    return {**service_json(conn, category, entry_count), "also_blocked_by": overlap.get(category["service_id"], [])}


def catalog_service_json(service: CatalogService) -> dict:
    return {"id": service.id, "name": service.name, "group": service.group, "listed": True,
            "entry_count": len(service.entries()),
            "skipped": [{"rule": rule.text, "reason": rule.reason} for rule in service.skipped()]}


def catalog_combo(conn, show_region_specific: bool) -> list[dict]:
    """Items for the "Add from catalog" picker -- `url` (the real v2fly
    raw-content URL, resolved here so the page never has to know how a
    catalog entry's file_path maps to one) rides along with the usual
    id/label. Region-specific entries (region NOT NULL) are excluded
    entirely unless "show region-specific categories" is on in Settings --
    filtered here, not just hidden, so an irrelevant family doesn't cost a
    search-result slot."""
    where = "" if show_region_specific else "WHERE region IS NULL"
    rows = conn.execute(f"SELECT * FROM category_catalog {where} ORDER BY display_name").fetchall()
    return [
        {"id": row["slug"], "label": row["display_name"],
         "url": category_catalog_sync.resolve_subscription_url(row["file_path"])}
        for row in rows
    ]


def _row_json(c) -> dict:
    return {"id": c["id"], "name": c["name"], "domain_count": c["domain_count"],
            "is_global": bool(c["is_global"]), "subscription_url": c["subscription_url"],
            "last_synced_at": c["last_synced_at"], "service_id": c["service_id"],
            "service_enabled": bool(c["service_enabled"])}


def _blocking_schedules(conn) -> dict[int, list[dict]]:
    """Each category's schedules, by name, with who they apply to. One with
    no internet at all is left out: its categories aren't used."""
    applies_to = AppliesTo(conn, SCHEDULE_ACCESS)
    found: dict[int, list[dict]] = defaultdict(list)
    for row in conn.execute(
        "SELECT sc.category_id, s.id, s.name, s.is_global FROM schedule_categories sc "
        "JOIN schedules s ON s.id = sc.schedule_id WHERE s.lockout_all = 0 ORDER BY s.name COLLATE NOCASE"
    ):
        found[row["category_id"]].append({"id": row["id"], "name": row["name"], "applies_to": applies_to.of(row)})
    return found


def list_view(conn) -> dict:
    rows = conn.execute(f"SELECT c.*, {matching.CATEGORY_DOMAIN_COUNT_SQL} AS domain_count FROM categories c "
                        "ORDER BY c.is_global DESC, c.name").fetchall()
    show_region_specific = db.get_setting(conn, "show_region_specific_categories", "0") == "1"
    applies_to = AppliesTo(conn, CATEGORY_ACCESS)
    schedules = _blocking_schedules(conn)
    items = [{**_row_json(c), "applies_to": applies_to.of(c), "schedules": schedules.get(c["id"], [])} for c in rows]
    return {"items": items, "max_scoped": matching.MAX_SCOPED_CATEGORY_DOMAINS,
            "catalog": [{"slug": i["id"], "label": i["label"], "url": i["url"]}
                        for i in catalog_combo(conn, show_region_specific)],
            "show_region_specific": show_region_specific}


def lookup(conn, hostname: str) -> list[dict]:
    """Every category whose list matches `hostname` (or a parent of it),
    flagging matches an override in that category exempts."""
    return [
        {"category": {"id": m["category"]["id"], "name": m["category"]["name"]},
         **patterns.pattern_json(m["pattern"]), "overridden": bool(m["overridden"])}
        for m in matching.find_categories_for_hostname(conn, hostname)
    ]


PRIVATE_SUBSCRIPTION_HOST_ERROR = (
    "That URL points at a private/internal address, which isn't allowed for a "
    "subscription URL -- it gets fetched automatically by a background job with "
    "no further checks."
)

_HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?)*$")


def validate_subscription_url(raw: str) -> str:
    """The normalized URL, or ServiceError(field="subscription_url").

    Guards against SSRF: the URL is fetched server-side later by
    common/category_fetch.py's background job, so pointing it at an
    internal address (this box's Technitium API, a router's admin page,
    a cloud metadata endpoint) must be refused here: common/fetch_target.py
    decides, and the fetch checks again. A hostname that only resolves to
    a private address (DNS rebinding) is a known residual gap."""
    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raw = "https://" + raw
    try:
        hostname = urlparse(raw).hostname
    except ValueError:
        hostname = None
    if not hostname or not _HOSTNAME_RE.match(hostname):
        raise ServiceError("categories.url.invalid", "That doesn't look like a valid URL.", field="subscription_url")
    if not FetchTarget(raw).is_public():
        raise ServiceError("categories.url.private", PRIVATE_SUBSCRIPTION_HOST_ERROR, field="subscription_url")
    return raw


def add_category(conn, name: str, subscription_url: str) -> Notice:
    """With a URL, the first sync runs right here (category_fetch's own
    20 s timeout) so a new category doesn't sit empty. A failure does NOT
    promise an automatic retry: the background refresh runs once a day and
    only while interception is up, so the message points at "Sync now"."""
    name = (name or "").strip()
    url = (subscription_url or "").strip() or None
    if not name:
        raise ServiceError("categories.add.required", "Name is required.", field="name")
    if url:
        url = validate_subscription_url(url)
    try:
        conn.execute(
            "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 0, ?)",
            (name, url, db.now_iso()),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("categories.add.duplicate", f"{name!r} already exists.",
                               params={"name": name}, status=409, field="name") from exc
        raise
    if not url:
        return Notice("categories.add.done", f"Added {name}.", {"name": name})
    category = conn.execute("SELECT * FROM categories WHERE name = ?", (name,)).fetchone()
    try:
        count = category_fetch.fetch_and_sync_category(conn, category)
    except category_fetch.CategoryFetchError as exc:
        return Notice(
            "categories.add.sync_failed",
            f"Added {name}, but the initial sync failed ({exc}) -- use \"Sync now\" on its own page to retry.",
            {"name": name, "detail": str(exc)}, level="error",
        )
    if count == 0:
        return Notice(
            "categories.add.sync_empty",
            f"Added {name}, but the initial sync found 0 recognizable domains -- this almost always means "
            "the URL isn't a supported format. Use \"Sync now\" on its own page after fixing it.",
            {"name": name}, level="error",
        )
    return Notice("categories.add.done_synced", f"Added {name} and synced {count} domains.",
                  {"name": name, "count": count})


def delete_category(conn, category_id) -> Notice:
    """Tombstones the name, or a deleted starter category (seed_defaults'
    DEFAULT_CATEGORIES, e.g. "Weapons") would come back on the next proxy
    start: seed()'s INSERT OR IGNORE can't tell "never created" from
    "removed on purpose"."""
    row = conn.execute("SELECT name FROM categories WHERE id = ?", (category_id,)).fetchone()
    _empty_before_delete(conn, category_id)
    conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
    if row is not None:
        db.add_deleted_category_name(conn, row["name"])
    conn.commit()
    return Notice("categories.delete.done", "Category removed.")


def _empty_before_delete(conn, category_id) -> None:
    """Removes a category's domains a chunk at a time, so deleting it
    doesn't cascade a whole list (up to ~950K rows) in one statement
    under the write lock (internal #166). The hash goes first: if this is cut
    short, the next sync refills the list instead of skipping it."""
    conn.execute("UPDATE categories SET last_subscription_hash = NULL WHERE id = ?", (category_id,))
    CategoryListStore(conn).delete_all_rows(category_id)


def bulk_delete(conn, category_ids: set[int]) -> Notice:
    if not category_ids:
        raise ServiceError("common.no_selection", "No categories selected.", params={"what": "categories"})
    placeholders = ",".join("?" * len(category_ids))
    # fetchall() first: add_deleted_category_name() runs its own statements.
    to_delete = conn.execute(f"SELECT name FROM categories WHERE id IN ({placeholders})",
                             tuple(category_ids)).fetchall()
    for row in to_delete:
        db.add_deleted_category_name(conn, row["name"])
    for category_id in category_ids:
        _empty_before_delete(conn, category_id)
    conn.execute(f"DELETE FROM categories WHERE id IN ({placeholders})", tuple(category_ids))
    conn.commit()
    n = len(to_delete)
    return Notice("categories.bulk_delete.done", f"Deleted {n} {_plural(n)}.", {"count": n})


def replace_category_access(conn, category_id, access: AccessSelection) -> None:
    """Replaces one category's whole block-target set (Everyone + users +
    groups + devices): the opposite polarity of domains.replace_domain_access.
    No commit, so a bulk caller can make one transaction."""
    CATEGORY_ACCESS.replace(conn, category_id, access)


def _domain_count(conn, category_id) -> int:
    return conn.execute("SELECT COUNT(*) AS c FROM category_domains WHERE category_id = ?",
                        (category_id,)).fetchone()["c"]


def update_access(conn, category_id, access: AccessSelection) -> Notice:
    """A category's whole block-target set. Any size can be scoped to
    people, groups or devices: the OptiGate DNS App matches each category's
    hashed set per client."""
    try:
        with db.transaction(conn):  # all or nothing, internal #75
            replace_category_access(conn, category_id, access)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("categories.access.done", "Access updated.")


def bulk_access(conn, category_ids: set[int], access: AccessSelection) -> Notice:
    """The same block targets for every checked category, in one
    transaction."""
    if not category_ids:
        raise ServiceError("common.no_selection", "No categories selected.", params={"what": "categories"})
    placeholders = ",".join("?" * len(category_ids))
    existing = [r["id"] for r in conn.execute(
        f"SELECT id FROM categories WHERE id IN ({placeholders})", tuple(category_ids))]
    try:
        with db.transaction(conn):
            for category_id in existing:
                replace_category_access(conn, category_id, access)
    except sqlite3.IntegrityError as exc:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    n = len(existing)
    return Notice("categories.bulk_access.done", f"Access updated for {n} {_plural(n)}.", {"count": n})


def bulk_sync(conn, category_ids: set[int]) -> Notice:
    """Syncs the checked categories that have a subscription. One bad source
    doesn't stop the rest; empty results, failures and manual-only ones are
    each named."""
    if not category_ids:
        raise ServiceError("common.no_selection", "No categories selected.", params={"what": "categories"})
    placeholders = ",".join("?" * len(category_ids))
    # A blocked service's category has no subscription: the controller keeps it in step with the catalog.
    rows = [r for r in conn.execute(f"SELECT * FROM categories WHERE id IN ({placeholders})", tuple(category_ids))
            if r["service_id"] is None]
    manual_only = [r["name"] for r in rows if not r["subscription_url"]]
    result = category_fetch.sync_categories(conn, {r["id"] for r in rows if r["subscription_url"]})
    synced = result.synced
    failed = dict(result.failed.values())
    total = sum(synced.values())
    level = "error" if not synced and (failed or manual_only) else "success"
    main = Notice("categories.bulk_sync.done", f"Synced {len(synced)} {_plural(len(synced))}, {total} domains total.",
                  {"count": len(synced), "total": total}, level)
    extra = []
    empty = [name for name, count in synced.items() if count == 0]
    if empty:
        names = ", ".join(empty)
        extra.append(Notice("categories.bulk_sync.empty",
                            f" 0 domains found (likely an unsupported URL format): {names}.", {"names": names}, level))
    if failed:
        details = ", ".join(f"{name} ({reason})" for name, reason in failed.items())
        extra.append(Notice("categories.bulk_sync.failed", f" Failed: {details}.", {"names": details}, level))
    if manual_only:
        names = ", ".join(manual_only)
        extra.append(Notice("categories.bulk_sync.manual_only",
                            f" Skipped (manual-only, no subscription set): {names}.", {"names": names}, level))
    return chain(main, extra)


def sync_all(conn) -> Notice:
    """Downloads every subscription category now. A full pass answers a
    download a restore asked the controller for (internal #356), so Health stops
    saying the lists are downloading; lists that failed are named."""
    requested = db.get_setting(conn, category_fetch.RUN_NOW_SETTING, "") or ""
    result = category_fetch.sync_categories(conn)
    category_fetch.answer_request(conn, requested)
    results = result.synced
    total = sum(results.values())
    empty = [name for name, count in results.items() if count == 0]
    level = "error" if empty or result.failed else "success"
    main = Notice("categories.sync_all.done", f"Synced {len(results)} {_plural(len(results))}, {total} domains total.",
                  {"count": len(results), "total": total}, level)
    extra = []
    if empty:
        names = ", ".join(empty)
        extra.append(Notice(
            "categories.sync_all.empty",
            f" {names} came back with 0 domains -- likely means that URL isn't a "
            "supported format (see the hint on the category's own page), not that the list is empty.",
            {"names": names}, level,
        ))
    if result.failed:
        details = ", ".join(f"{name} ({reason})" for name, reason in result.failed.values())
        extra.append(Notice("categories.sync_all.failed", f" Failed: {details}.", {"names": details}, level))
    return chain(main, extra)


def export_csv(conn) -> str:
    rows = conn.execute(f"SELECT c.*, {matching.CATEGORY_DOMAIN_COUNT_SQL} AS domain_count FROM categories c ORDER BY c.name")
    applies_to = AppliesTo(conn, CATEGORY_ACCESS)
    return csvexport.csv_response_text(
        ["Name", "Domain count", "Blocked for", "Subscription URL", "Last synced"],
        [[c["name"], c["domain_count"], applies_to.text(c),
          c["subscription_url"] or "", c["last_synced_at"] or ""] for c in rows],
    )


def access_of(conn, category_id) -> dict:
    row = category_or_404(conn, category_id)
    ids = {
        table: sorted(r[0] for r in conn.execute(
            f"SELECT {column} FROM {table} WHERE category_id = ?", (category_id,)))
        for table, column in (("category_users", "user_id"), ("category_groups", "group_id"),
                              ("category_devices", "device_id"))
    }
    return {"is_global": bool(row["is_global"]), "user_ids": ids["category_users"],
            "group_ids": ids["category_groups"], "device_ids": ids["category_devices"]}


def detail(conn, category_id, now_utc: datetime | None = None) -> dict:
    c = category_or_404(conn, category_id)
    count = _domain_count(conn, category_id)
    return {
        "category": {"id": c["id"], "name": c["name"], "is_global": bool(c["is_global"]),
                     "subscription_url": c["subscription_url"], "last_synced_at": c["last_synced_at"],
                     "service_id": c["service_id"], "service_enabled": bool(c["service_enabled"])},
        "service": None if c["service_id"] is None else _service_detail(conn, c, count),
        "domain_count": count,
        "over_threshold": count > matching.MAX_SCOPED_CATEGORY_DOMAINS,
        "max_scoped": matching.MAX_SCOPED_CATEGORY_DOMAINS,
        "access": access_of(conn, category_id),
        # The Schedules card (internal #256): the schedules it is in, and the
        # rest for the "Add to a schedule" picker.
        "schedules": schedules_with_category(conn, category_id, now_utc or datetime.now(timezone.utc)),
        "other_schedules": [
            {"id": s["id"], "name": s["name"], "lockout_all": bool(s["lockout_all"]),
             "is_fallback": bool(s["is_fallback"]), "is_global": bool(s["is_global"])}
            for s in conn.execute(
                "SELECT * FROM schedules s WHERE NOT EXISTS (SELECT 1 FROM schedule_categories sc "
                "WHERE sc.schedule_id = s.id AND sc.category_id = ?) ORDER BY s.name COLLATE NOCASE",
                (category_id,))
        ],
    }


def _schedule_for_link(conn, schedule_id):
    """The schedule a link names, or the stale-selection error when it was
    deleted since the page loaded."""
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    if row is None:
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409)
    return row


def add_to_schedule(conn, category_id, schedule_id) -> Notice:
    """Blocks a category while one schedule is on (internal #256): one
    schedule_categories row, nothing else about the schedule touched, so
    it can't overwrite a schedule being edited elsewhere. Adding to a
    full-lockout schedule is allowed, with a warning: the lockout blocks
    everything, as the schedule page says."""
    category = category_or_404(conn, category_id)
    schedule = _schedule_for_link(conn, schedule_id)
    try:
        with db.transaction(conn):
            added = conn.execute(
                "INSERT OR IGNORE INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)",
                (schedule_id, category_id),
            ).rowcount
            if added:
                system_events.log_event(
                    conn, "schedules", "info",
                    f"{category['name']} added to the schedule {schedule['name']} by {admin_name(conn)}.",
                )
    except sqlite3.IntegrityError as exc:  # deleted between the check and the insert
        raise ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409) from exc
    if not added:
        return Notice("categories.schedules.already_in", f"{category['name']} is already in {schedule['name']}.",
                      {"name": category["name"], "schedule": schedule["name"]})
    notice = Notice("categories.schedules.added",
                    f"{category['name']} is now blocked while {schedule['name']} is on.",
                    {"name": category["name"], "schedule": schedule["name"]})
    extra = []
    if schedule["lockout_all"]:
        extra.append(Notice(
            "categories.schedules.lockout_note",
            f" {schedule['name']} is a full lockout: it blocks all internet, so its categories have no effect.",
            {"schedule": schedule["name"]}, level="warning",
        ))
    return chain(notice, [*extra, apply_note(conn)])


def remove_from_schedule(conn, category_id, schedule_id) -> Notice:
    """Stops blocking a category during one schedule: deletes that one
    schedule_categories row and nothing else (internal #256)."""
    category = category_or_404(conn, category_id)
    schedule = _schedule_for_link(conn, schedule_id)
    with db.transaction(conn):
        removed = conn.execute(
            "DELETE FROM schedule_categories WHERE schedule_id = ? AND category_id = ?", (schedule_id, category_id)
        ).rowcount
        if removed:
            system_events.log_event(
                conn, "schedules", "info",
                f"{category['name']} removed from the schedule {schedule['name']} by {admin_name(conn)}.",
            )
    if not removed:
        return Notice("categories.schedules.not_in", f"{category['name']} isn't in {schedule['name']}.",
                      {"name": category["name"], "schedule": schedule["name"]})
    notice = Notice("categories.schedules.removed",
                    f"{category['name']} is no longer blocked by {schedule['name']}.",
                    {"name": category["name"], "schedule": schedule["name"]})
    return chain(notice, [apply_note(conn)])


def domains_page(conn, category_id, q: str, page: int, per_page: int) -> tuple[list[dict], PageInfo]:
    """One page of a category's domains. A real subscription list can pass
    900,000 rows, so this is LIMIT/OFFSET in SQL, ORDER BY pattern alone so
    the unfiltered path is served off the UNIQUE(category_id, pattern) index.
    `q` is a LIKE search: a leading-wildcard LIKE can't use that index, so a
    search on a huge category is a sequential scan -- still one page of
    rows returned, and far faster than paging by hand. It matches the text
    the Pattern column shows (patterns.pattern_search_sql())."""
    category_or_404(conn, category_id)
    where = "WHERE category_id = ? "
    params: list = [category_id]
    if q:
        search_sql, search_params = patterns.pattern_search_sql("pattern", q)
        where += f"AND {search_sql} "
        params += search_params
    filtered = conn.execute("SELECT COUNT(*) AS c FROM category_domains " + where, params).fetchone()["c"]
    info = PageInfo.clamp(page, per_page, filtered)
    rows = conn.execute(
        "SELECT * FROM category_domains " + where + "ORDER BY pattern LIMIT ? OFFSET ?",
        params + [info.per_page, info.offset],
    ).fetchall()
    return [{"id": r["id"], **patterns.pattern_json(r["pattern"]), "source": r["source"]} for r in rows], info


def add_domain(conn, category_id, pattern: str, is_regex: bool) -> Notice:
    stored = patterns.parse_domain_pattern(pattern, is_regex)
    _refuse_service_entries(category_or_404(conn, category_id))
    with db.transaction(conn):
        added = conn.execute(
            "INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at) "
            "VALUES (?, ?, 'manual', ?)",
            (category_id, stored, db.now_iso()),
        ).rowcount
        if added:
            db.bump_category_domains_version(conn, category_id)
    return Notice("categories.domains.add.done", "Domain added.", {"pattern": stored})


def bulk_add_domains(conn, category_id, text: str) -> Notice:
    """One bare domain, domain+path or full URL per line: "www." stripped,
    duplicates skipped, each stored as an escaped literal. One transaction
    for the whole paste."""
    hosts = sorted({h for h in (patterns.extract_domain(line) for line in (text or "").splitlines()) if h})
    if not hosts:
        raise ServiceError("categories.domains.bulk_add.none_usable",
                           "No usable domains found in the pasted text.", field="patterns")
    _refuse_service_entries(category_or_404(conn, category_id))
    with db.transaction(conn):
        added = 0
        for host in hosts:
            added += conn.execute(
                "INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at) "
                "VALUES (?, ?, 'manual', ?)",
                (category_id, re.escape(host), db.now_iso()),
            ).rowcount
        if added:
            db.bump_category_domains_version(conn, category_id)
    n = len(hosts)
    return Notice("categories.domains.bulk_add.done", f"Added {n} domain{'s' if n != 1 else ''}.", {"count": n})


def delete_domain(conn, category_domain_id) -> tuple[Notice, int]:
    """Only manual rows are removed; a subscription row stays (the next
    sync would bring it back anyway). Returns the notice and the category
    id (the classic page redirects there)."""
    row = conn.execute("SELECT category_id FROM category_domains WHERE id = ?", (category_domain_id,)).fetchone()
    if row is None:
        raise not_found("categories.domains.not_found", "That domain no longer exists.")
    _refuse_service_entries(category_or_404(conn, row["category_id"]))
    with db.transaction(conn):
        removed = conn.execute(
            "DELETE FROM category_domains WHERE id = ? AND source = 'manual'", (category_domain_id,)
        ).rowcount
        if removed:
            db.bump_category_domains_version(conn, row["category_id"])
    return Notice("categories.domains.delete.done", "Domain removed."), row["category_id"]


def sync_now(conn, category_id) -> Notice:
    category = category_or_404(conn, category_id)
    _refuse_service_entries(category)
    try:
        count = category_fetch.fetch_and_sync_category(conn, category)
    except category_fetch.CategoryFetchError as exc:
        return Notice("categories.sync.failed", f"Sync failed: {exc}", {"detail": str(exc)}, level="error")
    if count == 0:
        # A fetch can succeed against a webpage, which parses to nothing:
        # 0 is flagged as a likely wrong format, not a normal refresh.
        return Notice(
            "categories.sync.empty",
            "Fetched successfully but found 0 recognizable domains -- this almost always means the URL "
            "isn't a supported format (see the hint above), not that the list is genuinely empty.",
            level="error",
        )
    return Notice("categories.sync.done", f"Synced {count} domains.", {"count": count})


def update_subscription(conn, category_id, raw_url: str) -> Notice:
    """Changes or clears the URL without recreating the category (which
    would lose its access, manual domains and overrides). The old source's
    synced rows and last_synced_at go; manual rows never do."""
    category = category_or_404(conn, category_id)
    _refuse_service_entries(category)
    raw_url = (raw_url or "").strip()
    new_url = validate_subscription_url(raw_url) if raw_url else None
    if new_url == category["subscription_url"]:
        return Notice("categories.subscription.no_change", "No change.")
    with db.transaction(conn):
        conn.execute("DELETE FROM category_domains WHERE category_id = ? AND source = 'subscription'", (category_id,))
        conn.execute("UPDATE categories SET subscription_url = ?, last_synced_at = NULL WHERE id = ?",
                     (new_url, category_id))
        db.bump_category_domains_version(conn, category_id)

    if new_url:
        return Notice("categories.subscription.set", 'Subscription URL updated -- click "Sync now" to fetch it.')
    return Notice("categories.subscription.cleared",
                  "Subscription removed -- this category is manual-only now. "
                  "Existing manually-added domains are untouched.")
