"""Switching integrations on and off (internal #172), and the
Crunchyroll integration page: every user's show approvals in one place
(the internal planning notes). The Crunchyroll part moved from dashboard.py's
integrations routes with the same checks, order and wording."""
from __future__ import annotations

import crunchyroll_defaults
import db
import integration_registry
import integration_switch
import policy_snapshot
import system_events
from policy_class import PolicyClass, bump_eligible, classify_device
from services.admin import display_name as admin_name
from services.dns_apply import apply_note
from services.integration_audience import IntegrationAudience
from services.patterns import pattern_json
from services.result import Notice, ServiceError, chain, not_found
from services.users import SHOW_APPROVALS, grant_show, resolve_series


def _switchable(key: str) -> str:
    """The key, when it names an integration this service can switch.
    YouTube has its own page and service (services/youtube.py)."""
    try:
        managed = integration_switch.manages_rows(key)
    except KeyError:
        managed = False
    if not managed:
        raise not_found("integrations.not_found", "There is no integration by that name to switch here.")
    return key


def set_enabled(conn, key: str, enabled: bool) -> Notice:
    """The household switch. On creates the integration's domain rows (or
    puts back what was stashed); off stashes them, so nothing about its
    sites differs from an install that never had it. Approvals and who is
    switched on are kept either way."""
    entry = integration_registry.get(_switchable(key))
    was = integration_registry.enabled(conn, key)
    with db.transaction(conn):
        integration_switch.set_enabled(conn, key, enabled)
        if was != enabled:
            system_events.log_event(
                conn, "integrations", "info",
                f"{entry.name} integration switched {'on' if enabled else 'off'} by {admin_name(conn)}.",
            )
    if enabled:
        notice = Notice("integrations.switch.on",
                        f"{entry.name} integration is on. Switch it on for the people it should manage.",
                        {"name": entry.name})
    else:
        notice = Notice("integrations.switch.off",
                        f"{entry.name} integration is off. Approvals and settings are kept.",
                        {"name": entry.name})
    return chain(notice, [apply_note(conn)])


def set_person(conn, key: str, user_id: int, enabled: bool) -> Notice:
    """One person's switch: whether the integration manages them. Refused
    while the household switch is off, as YouTube's is."""
    entry = integration_registry.get(_switchable(key))
    user = conn.execute("SELECT id, display_name, username FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise not_found("integrations.person.not_found", "That person no longer exists.")
    if not integration_registry.enabled(conn, key):
        raise ServiceError("integrations.disabled", f"Turn on {entry.name} integration first.",
                           params={"name": entry.name}, status=409)
    was = integration_registry.enabled_for_user(conn, key, user_id)
    with db.transaction(conn):
        integration_switch.set_person(conn, key, user_id, enabled)
        if was != enabled:
            system_events.log_event(
                conn, "integrations", "info",
                f"{entry.name} integration switched {'on' if enabled else 'off'} for {user['username']} "
                f"by {admin_name(conn)}.",
            )
    if enabled:
        return Notice("integrations.person.on", f"{entry.name} integration is on for {user['display_name']}.",
                      {"name": entry.name, "who": user["display_name"]})
    return Notice(
        "integrations.person.off",
        f"{entry.name} integration is off for {user['display_name']}. It no longer restricts them.",
        {"name": entry.name, "who": user["display_name"]},
    )


def _devices_by_user(conn) -> dict[int | None, list[dict]]:
    """Every filtered device, with whether the proxy can decrypt on it,
    under its person's id (None: a shared device). A bump-mode site is
    refused in DNS on a device that isn't SSL-Bump eligible
    (controller/dns_rules.py DomainDenyRules), so those are the devices Crunchyroll is
    blocked on while it is on. Ignored devices aren't filtered at all and
    are left out."""
    devices: dict[int | None, list[dict]] = {}
    for row in conn.execute(
        "SELECT d.id, d.label, d.mac_address, d.user_id, d.ignored, d.quarantined_at, d.is_authenticated, "
        "d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login, "
        "COALESCE(g.ignored, 0) AS group_ignored "
        "FROM devices d LEFT JOIN groups g ON g.id = d.group_id "
        "ORDER BY d.label COLLATE NOCASE, d.mac_address"
    ):
        group_ignored = bool(row["group_ignored"])
        if classify_device(row, group_ignored) is PolicyClass.BYPASS:
            continue
        devices.setdefault(row["user_id"], []).append(
            {"id": row["id"], "label": row["label"] or row["mac_address"],
             "bump_eligible": bump_eligible(row, group_ignored)})
    return devices


def _rule_in_the_way(conn) -> dict | None:
    """The parent's own rule for one of Crunchyroll's addresses that is used instead of the show
    check, or None (internal #823): of two rules that match an address, the older one decides."""
    policy = policy_snapshot.SHARED.get(conn)

    for host in crunchyroll_defaults.SITE_HOSTS:
        rule = policy.find_domain(host)
        if rule is not None and rule["pattern"] != crunchyroll_defaults.DOMAIN_PATTERN:
            return {"id": rule["id"], **pattern_json(rule["pattern"])}

    return None


def crunchyroll_view(conn) -> dict:
    series: list[dict] = []
    by_id: dict[str, dict] = {}
    for r in conn.execute(
        "SELECT us.series_id, us.series_name, u.id AS user_id, u.display_name "
        "FROM user_shows us JOIN users u ON u.id = us.user_id "
        "ORDER BY us.series_name COLLATE NOCASE, u.display_name COLLATE NOCASE"
    ):
        entry = by_id.get(r["series_id"])
        if entry is None:
            entry = {"series_id": r["series_id"], "series_name": r["series_name"], "users": []}
            by_id[r["series_id"]] = entry
            series.append(entry)
        entry["users"].append({"id": r["user_id"], "name": r["display_name"]})
    # Who is switched on, whether or not the household switch is: the
    # page shows what switching it on would start managing.
    switched_on = {r["user_id"] for r in conn.execute(
        "SELECT user_id FROM integration_people WHERE integration = ?", (integration_registry.CRUNCHYROLL,))}
    show_counts = {r["user_id"]: r["c"] for r in conn.execute(
        "SELECT user_id, COUNT(*) AS c FROM user_shows GROUP BY user_id")}
    devices = _devices_by_user(conn)
    household = [device for owned in devices.values() for device in owned]
    players = sorted(integration_registry.decrypted_patterns())
    marks = ", ".join("?" for _ in players)
    return {
        "enabled": integration_registry.enabled(conn, integration_registry.CRUNCHYROLL),
        "has_stash": integration_switch.has_stash(conn, integration_registry.CRUNCHYROLL),
        "rule_in_the_way": (
            _rule_in_the_way(conn) if integration_registry.enabled(conn, integration_registry.CRUNCHYROLL) else None
        ),
        # Household totals for the confirmation popups, shared devices included.
        "devices_decrypted": sum(device["bump_eligible"] for device in household),
        "devices_blocked": sorted(
            (device["label"] for device in household if not device["bump_eligible"]), key=str.casefold),
        "series": series,
        # Shows nobody switched on still has on their Kids Dashboard list (internal #226).
        "unwatched": IntegrationAudience(conn, SHOW_APPROVALS).unwatched(),
        "known_series": [
            {"series_id": r["series_id"], "series_name": r["series_name"]} for r in conn.execute(
                "SELECT DISTINCT series_id, series_name FROM user_shows ORDER BY series_name COLLATE NOCASE"
            )
        ],
        "users": [
            {
                "id": r["id"], "display_name": r["display_name"], "enabled": r["id"] in switched_on,
                "shows": show_counts.get(r["id"], 0),
                "devices": devices.get(r["id"], []),
            }
            for r in conn.execute(
                "SELECT id, display_name FROM users ORDER BY display_name COLLATE NOCASE"
            )
        ],
        # protected=1: infrastructure this integration depends on (seeded
        # CDNs, SSO, crunchyroll.com itself) -- read-only here, and kept off
        # the general Domains page so nobody deletes one by mistake. An
        # integration's decrypted host (a player's or a site's) is
        # protected too, but it belongs to its own integration's page.
        "required_domains": [
            {"id": d["id"], **pattern_json(d["pattern"]), "mode": d["mode"], "note": d["note"]}
            for d in conn.execute(
                f"SELECT id, pattern, mode, note FROM domains WHERE protected = 1 AND pattern NOT IN ({marks}) "
                "ORDER BY pattern",
                players,
            )
        ],
    }


def approve_for_users(conn, user_ids: list[int], *, existing_series_id: str = "", url: str = "",
                      name: str = "") -> Notice:
    """Approve one show (picked from those on record, or a pasted URL) for
    every given user. The user check comes first, before the URL is even
    looked at; ids that no longer exist are dropped."""
    if not user_ids:
        raise ServiceError(
            "integrations.crunchyroll.no_users", "Pick at least one user to approve the show for.",
            field="user_ids",
        )
    series_id, series_name = resolve_series(conn, existing_series_id=existing_series_id, url=url, name=name)
    valid = {r["id"] for r in conn.execute("SELECT id FROM users")}
    targets = [uid for uid in user_ids if uid in valid]
    if not targets:
        raise ServiceError("integrations.crunchyroll.users_gone", "None of those users exist anymore.")
    with db.transaction(conn):
        grant_show(conn, targets, series_id, series_name)
        # Approving a show for someone means managing them (internal #172): without
        # this, the approval would do nothing for a person who is switched off.
        for uid in targets:
            integration_switch.set_person(conn, integration_registry.CRUNCHYROLL, uid, True)
    return Notice(
        "integrations.crunchyroll.approved", f"Approved {series_name} for {len(targets)} user(s).",
        {"name": series_name, "count": len(targets)},
    )


def remove_from_all(conn, series_id: str) -> Notice:
    removed = conn.execute("DELETE FROM user_shows WHERE series_id = ?", (series_id,)).rowcount
    conn.commit()
    if not removed:
        raise ServiceError("integrations.crunchyroll.not_approved", "That show wasn't approved for anyone.")
    return Notice(
        "integrations.crunchyroll.removed_all", f"Removed the show from {removed} user(s).", {"count": removed},
    )


def remove_from_one(conn, series_id: str, user_id) -> Notice:
    conn.execute("DELETE FROM user_shows WHERE user_id = ? AND series_id = ?", (user_id, series_id))
    conn.commit()
    return Notice("integrations.crunchyroll.removed_from_user", "Removed.")


def keep_unwatched_show(conn, series_id: str) -> Notice:
    """A parent keeps a show nobody has on their list any more (internal #226)."""
    return IntegrationAudience(conn, SHOW_APPROVALS).keep(series_id)
