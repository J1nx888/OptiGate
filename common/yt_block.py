#!/usr/bin/env python3
"""Is YouTube blocked for this device right now by something OTHER than the
YouTube integration -- a category (always-on, or through a schedule that is
active now) or the Domains page (internal #139, owner decision 2026-10-03)?

The rule: the integration decides HOW YouTube is watched (only approved
videos, on the Watch page); categories, schedules and domain assignment
still decide WHETHER. So when youtube.com is blocked for a kid right now
-- "no YouTube during School" -- the Watch page is blocked too, and the
controller denies the embedded player's host at DNS for that device
(controller/dns_rules.py EmbeddedPlayerRules).

Used by the controller and the dashboard, which both have the time-zone
data schedules need. The proxy never calls this: the DNS rule does the
enforcing there.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

import integration_registry
import site_policy
from integration_categories import CategoryScope
from site_policy import SitePolicy

# The names the question is asked about. A category or domain rule that
# blocks the site blocks "YouTube" in the sense a parent means it; one that
# blocks the embedded player's host blocks the only thing the Watch page
# plays through, so it counts too (and the controller must not exempt that
# host from safe search for the device, see controller/dns_rules.py
# EmbeddedPlayerRules).
# From the registry (integration_registry.Embed.blocking_hosts).
BLOCKING_HOSTS = integration_registry.get(integration_registry.YOUTUBE).embed.blocking_hosts


# What block_reason() reports as the cause.
KIND_SCHEDULE = site_policy.KIND_SCHEDULE
KIND_CATEGORY = site_policy.KIND_CATEGORY
KIND_DOMAIN = site_policy.KIND_DOMAIN


def block_reason(
    conn: sqlite3.Connection, device: sqlite3.Row, now: datetime | None = None
) -> tuple[str, str] | None:
    """`(kind, name)` when youtube.com (or the embedded player's host) is
    blocked for `device` at `now`, else None: `("schedule", its name)`,
    `("category", its name)` or `("domain", "")`. The Watch page shows it
    so a kid knows why (owner request 2026-10-03). Blocked means: by a category
    (assigned to it, or gated by a schedule that is active for it now) or
    by the Domains page (youtube.com is a managed domain the device isn't
    assigned). The YouTube integration's own deny of youtube.com is not
    counted: that one is how the Watch page works, not a reason to block
    it, and neither is a category a parent unticked for YouTube
    (common/integration_categories.py). A device with no id (an orphaned binding) is never "blocked" here;
    it has no YouTube integration either. The rules themselves are
    site_policy.SitePolicy's, shared with the Kids Dashboard's checker."""
    scope = CategoryScope(conn, integration_registry.get(integration_registry.YOUTUBE))
    found = SitePolicy(conn).first_block(device, BLOCKING_HOSTS, now, scope)
    return None if found is None else (found.kind, found.name)
