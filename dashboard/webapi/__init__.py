"""JSON API for the SPA, mounted at /api/v1 (spa/steps/03-api-foundation.md).

create_api_blueprint() builds a fresh Blueprint on every call on purpose:
the test suite importlib.reload()s dashboard.py for every test, which
creates a new Flask app, and Flask refuses to add routes to a Blueprint
that is already registered on an app."""
from __future__ import annotations

from flask import Blueprint

from webapi import (
    allowlist, auth_routes, categories, context, devices, domains, errors, events, groups, guards, health, integrations,
    meta, overrides, report, schedules, settings, users, youtube,
)

API_PREFIX = "/api/v1"

# Route modules, in registration order. Each page step appends its module.
ROUTE_MODULES = [
    auth_routes, meta, settings, events, health, users, overrides, integrations, domains, allowlist, categories,
    schedules, devices, groups, report, youtube,
]


def create_api_blueprint() -> Blueprint:
    bp = Blueprint("api", __name__, url_prefix=API_PREFIX)
    guards.install(bp)
    errors.install(bp)
    bp.teardown_request(context.close_conn)
    for module in ROUTE_MODULES:
        module.register(bp)
    return bp
