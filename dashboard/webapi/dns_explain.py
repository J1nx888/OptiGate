"""Check a name: the OptiGate DNS App's own decision for a name, explained (services/dns_explain.py)."""
from __future__ import annotations

from flask import jsonify, request

from services import dns_explain
from webapi import context


def register(bp) -> None:
    @bp.get("/dns/explain")
    def get_dns_explain():
        """?name=&qtype= with ?device= or ?client=; reads only, so a GET (admin session, no CSRF token)."""
        return jsonify(dns_explain.DnsExplain(context.conn()).view(request.args))
