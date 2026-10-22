"""Success envelopes."""
from __future__ import annotations

from flask import jsonify

from services.pagination import PageInfo
from services.result import Notice


def notice(result: Notice, status: int = 200, **extra):
    response = jsonify({"notice": result.to_json(), **extra})
    response.status_code = status
    return response


def items(rows: list, **extra):
    return jsonify({"items": rows, **extra})


def paginated(rows: list, info: PageInfo, **extra):
    return jsonify({"items": rows, "page": info.to_json(), **extra})
