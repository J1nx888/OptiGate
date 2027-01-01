"""JSON API for the SPA, mounted at /api/v1 (the internal planning notes).

create_api_blueprint() builds a fresh Blueprint on every call on purpose:
the test suite importlib.reload()s dashboard.py for every test, which
creates a new Flask app, and Flask refuses to add routes to a Blueprint
that is already registered on an app."""
from __future__ import annotations

from flask import Blueprint

import integration_folders
from webapi import (
    admin_phones, allowlist, auth_routes, away_from_home, blocked_services, categories, context, devices, dns_explain,
    dns_pinning, domains, errors, events, filter_lists, groups, guards, health, holidays, home, integrations,
    kids_alerts, local_names, managed_devices, meta, overrides, phone_messages, report, schedules, settings, site_check, target_sites,
    technitium_versions, updates, users, youtube,
)

API_PREFIX = "/api/v1"

# Route modules, in registration order. Each page step appends its module;
# each integration folder's webapi.py follows (common/integration_folders.py).
ROUTE_MODULES = [
    auth_routes, meta, home, settings, events, health, users, overrides, integrations, domains, allowlist, categories,
    blocked_services, filter_lists, schedules, holidays, devices, groups, report, youtube, kids_alerts, local_names,
    technitium_versions, away_from_home, dns_pinning, admin_phones, managed_devices, phone_messages, dns_explain,
    site_check, target_sites, updates, *(module for _, module in integration_folders.FOLDERS.modules("webapi")),
]


def create_api_blueprint() -> Blueprint:
    bp = Blueprint("api", __name__, url_prefix=API_PREFIX)
    guards.install(bp)
    errors.install(bp)
    bp.teardown_request(context.close_conn)
    for module in ROUTE_MODULES:
        module.register(bp)
    return bp
