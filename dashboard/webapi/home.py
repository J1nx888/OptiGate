"""The Home page and its search box (internal #771)."""
from __future__ import annotations

from flask import jsonify, request

from services.home import HomeView
from services.search import Search
from webapi import context

_MAX_SEARCH = 100


def register(bp) -> None:
    @bp.get("/home")
    def home():
        return jsonify(HomeView(context.conn()).to_json())

    @bp.get("/search")
    def search():
        return jsonify({"items": Search(context.conn(), request.args.get("q", "")[:_MAX_SEARCH]).results()})
