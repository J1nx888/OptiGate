"""One JSON error format for the whole API."""
from __future__ import annotations

import logging

from flask import jsonify, request
from werkzeug.exceptions import HTTPException

from services.result import ServiceError

log = logging.getLogger("dashboard.api")

API_PATH_PREFIX = "/api/"


class ApiError(Exception):
    """An API-level failure (auth, CSRF, malformed request) -- as opposed to
    ServiceError, a business-rule failure raised by the services layer."""

    def __init__(self, status: int, code: str, text: str, *, params=None, field=None, headers=None):
        super().__init__(text)
        self.status = status
        self.code = code
        self.text = text
        self.params = params or {}
        self.field = field
        self.headers = headers or {}


def error_body(code: str, text: str, params=None, field=None) -> dict:
    body = {"code": code, "text": text, "params": params or {}}
    if field:
        body["field"] = field
    return {"error": body}


def _json(status: int, body: dict, headers=None):
    response = jsonify(body)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    for key, value in (headers or {}).items():
        response.headers[key] = value
    return response


def install(bp) -> None:
    @bp.errorhandler(ApiError)
    def _api_error(exc: ApiError):
        return _json(exc.status, error_body(exc.code, exc.text, exc.params, exc.field), exc.headers)

    @bp.errorhandler(ServiceError)
    def _service_error(exc: ServiceError):
        return _json(exc.status, error_body(exc.code, exc.text, exc.params, exc.field))

    @bp.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        code = exc.code or 500
        return _json(code, error_body(f"http.{code}", exc.description or exc.name))

    @bp.errorhandler(Exception)
    def _unexpected(exc: Exception):
        log.exception("unhandled error in %s %s", request.method, request.path)
        return _json(500, error_body(
            "server.internal",
            "Something went wrong on the dashboard. Details are in the dashboard container's log.",
        ))


def install_app_handlers(app) -> None:
    """404/405 for URLs under /api/ never reach the blueprint (no route
    matched), so they're handled at app level: JSON under /api/, the
    normal Werkzeug page everywhere else."""

    @app.errorhandler(404)
    def _not_found(exc: HTTPException):
        if request.path.startswith(API_PATH_PREFIX):
            return _json(404, error_body("http.404", "No such API endpoint."))
        return exc.get_response()

    @app.errorhandler(405)
    def _method_not_allowed(exc: HTTPException):
        if request.path.startswith(API_PATH_PREFIX):
            return _json(405, error_body("http.405", "That method isn't allowed here."))
        return exc.get_response()
