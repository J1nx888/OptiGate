"""App-wide metadata and picker lookups."""
from __future__ import annotations

import zoneinfo

from flask import g, jsonify, request

import db
import integration_registry
import tunnel
from services import backlinks
from services import health as health_service
from services import youtube as youtube_service
from services.folder_requests import FolderRequests
from services.home import NeedsParent
from services.integrations_overview import IntegrationsOverview
from services.safety_alerts import SafetyAlerts
from services.safety_findings import SafetyFindings
from services.stopped_checkins import StoppedCheckins
from services.updates import Updates
from services.remote_admin import is_away
from webapi import context


def register(bp) -> None:
    @bp.get("/meta")
    def meta():
        conn = context.conn()
        health = health_service.health_counts(conn)
        return jsonify({
            "household_time_zone": db.get_setting(conn, "household_time_zone", "UTC") or "UTC",
            "pending_approval_count": health_service.pending_approval_count(conn),
            "interception_down": health_service.interception_down(conn),
            # Interception turned off from the dashboard, for every page's
            # banner (internal #142); null while it is on.
            "interception_off": health_service.interception_off_json(conn),
            # Protected devices that are Not seen, by name, for every page's
            # banner (internal #214): the parents' ntfy alert names none.
            "away_not_seen": tunnel.not_seen_devices(conn),
            # Managed phones that stopped checking in while their tunnel
            # stayed connected, by name (controller/managed_checkins.py).
            "checkins_stopped": StoppedCheckins(conn).all(),
            # Signed in from an admin phone that is away from home now (internal #247).
            "remote": is_away(g.get("admin_phone")),
            # Red and amber parts of System > Health, for the sidebar.
            "health_problems": health["problems"],
            "health_warnings": health["warnings"],
            # How many things on Home wait for a parent (internal #771).
            "needs_parent": NeedsParent(conn).count(),
            # A newer OptiGate release, for every page's banner (internal #749).
            "update_available": Updates(conn).available_version(),
            # Managed phones where safety scanning can't fully work, for
            # every page's banner (internal #534).
            "safety_alerts": SafetyAlerts(conn).open(),
            "safety_findings": SafetyFindings(conn).banner(),
            # Kids' YouTube requests waiting for a parent (the sidebar's "!").
            "youtube_pending_requests": youtube_service.pending_request_count(conn),
            # The same for each integration folder, by key.
            "integration_requests": FolderRequests(conn).counts(),
            # Which integrations are switched on, for the sidebar (internal #172).
            "integrations": IntegrationsOverview(conn).switched_on(),
            # Where an approved thing opens on its service (internal #228).
            "admin_links": integration_registry.admin_links(),
        })

    @bp.get("/lookups/entities")
    def lookup_entities():
        """Everything the user/group/device pickers offer, in the legacy
        _entity_combo() order and labels."""
        conn = context.conn()
        users = conn.execute("SELECT id, username, display_name FROM users ORDER BY username").fetchall()
        groups = conn.execute("SELECT id, name, ignored FROM groups ORDER BY name").fetchall()
        devices = conn.execute(
            "SELECT id, label, mac_address FROM devices ORDER BY COALESCE(label, mac_address)"
        ).fetchall()
        return jsonify({
            "users": [{"id": u["id"], "label": u["display_name"], "username": u["username"]} for u in users],
            "groups": [{"id": g["id"], "label": g["name"], "ignored": bool(g["ignored"])} for g in groups],
            "devices": [
                {"id": d["id"], "label": d["label"] or d["mac_address"], "mac_address": d["mac_address"]}
                for d in devices
            ],
        })

    @bp.get("/lookups/origin")
    def lookup_origin():
        """The page a detail page was opened from (?from=user:3), for the
        SPA's "Back to ..." link; null when invalid or gone (the internal planning notes)."""
        return jsonify(backlinks.resolve_origin(context.conn(), request.args.get("from")))

    @bp.get("/lookups/time-zones")
    def lookup_time_zones():
        # Server-side list: validation uses zoneinfo, so the browser's own
        # Intl list (which can differ) must not be offered.
        return jsonify({"items": sorted(zoneinfo.available_timezones())})
