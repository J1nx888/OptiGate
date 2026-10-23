"""App-wide metadata and picker lookups."""
from __future__ import annotations

import zoneinfo

from flask import jsonify, request

import db
import integration_registry
from services import backlinks
from services import health as health_service
from services import youtube as youtube_service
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
            # Red and amber parts of Health → Overview, for the sidebar.
            "health_problems": health["problems"],
            "health_warnings": health["warnings"],
            # Kids' YouTube requests waiting for a parent (the sidebar's "!").
            "youtube_pending_requests": youtube_service.pending_request_count(conn),
            # Which integrations are switched on, for the sidebar (internal #172).
            "integrations": {
                entry.key: integration_registry.enabled(conn, entry.key)
                for entry in integration_registry.all_integrations()
            },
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
