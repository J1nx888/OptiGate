"""Rules > "Can they open it?" (services/site_check.py)."""
from __future__ import annotations

from flask import jsonify, request

import plain_number
from services.site_check import PersonSiteCheck
from webapi import context


def register(bp) -> None:
    @bp.get("/site-check")
    def get_site_check():
        """?user=&site=; reads only, so a GET (admin session, no CSRF token)."""
        user_id = plain_number.parse(request.args.get("user") or "")
        return jsonify(PersonSiteCheck(context.conn(), user_id).view(request.args.get("site") or ""))
