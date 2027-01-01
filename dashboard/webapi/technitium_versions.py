"""DNS server versions API (Settings -> Network, docs/dashboard/api.md)."""
from __future__ import annotations

from flask import jsonify

from services import technitium_versions
from webapi import context, payload, responses

_VERSION_MAX_LENGTH = 20


def register(bp) -> None:
    @bp.get("/dns/versions")
    def dns_versions_view():
        return jsonify(technitium_versions.TechnitiumVersions(context.conn()).view())

    @bp.post("/dns/versions/check")
    def dns_versions_check():
        payload.json_body()
        return responses.notice(technitium_versions.TechnitiumVersions(context.conn()).request_check())

    @bp.post("/dns/versions/switch")
    def dns_versions_switch():
        body = payload.json_body()
        return responses.notice(technitium_versions.TechnitiumVersions(context.conn()).request_switch(
            body.text("version", required=True, max_len=_VERSION_MAX_LENGTH),
            from_source=body.flag("from_source")))
