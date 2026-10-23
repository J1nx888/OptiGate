"""Serves the built SPA (spa/dist, copied to /app/spa_dist in the image)
at /app/ -- the internal planning notes.

- /app/assets/<file>: Vite's content-hashed files, cached for a year.
- /app/ and any other /app/<path>: index.html, never cached, so a deploy
  is picked up on the next navigation. The SPA router handles the path.
- Every response gets the SPA's Content-Security-Policy.
- If the build isn't present (a dev checkout, or an image built before
  step 08), /app/ says so with a 503 instead of a broken page."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, Response, send_from_directory

SPA_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    # MUI's Emotion engine injects <style> elements at runtime.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "manifest-src 'self'",
    "worker-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

_IMMUTABLE = "public, max-age=31536000, immutable"


def spa_dist_dir(app: Flask) -> Path:
    configured = app.config.get("OG_SPA_DIST") or os.environ.get("OG_SPA_DIST")
    return Path(configured) if configured else Path(__file__).parent / "spa_dist"


def is_built(app: Flask) -> bool:
    """Whether this image/checkout has the SPA build (the internal planning notes: nothing
    may point the admin at /app/ when it would only answer 503)."""
    return (spa_dist_dir(app) / "index.html").is_file()


def _harden(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = SPA_CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def register(app: Flask) -> None:
    # Flask redirects /app to /app/ (strict slashes) automatically.
    @app.get("/app/", defaults={"subpath": ""})
    @app.get("/app/<path:subpath>")
    def spa(subpath: str):
        dist = spa_dist_dir(app)
        if not (dist / "index.html").is_file():
            return _harden(Response(
                "The new OptiGate interface isn't included in this build. "
                "Use the classic interface at / for now.",
                503, {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            ))
        if subpath.startswith("assets/"):
            # send_from_directory uses safe_join: ../ escapes and missing
            # files are a plain 404 (never index.html served as JavaScript).
            response = send_from_directory(dist, subpath)
            response.headers["Cache-Control"] = _IMMUTABLE
        else:
            response = send_from_directory(dist, "index.html")
            response.headers["Cache-Control"] = "no-store"
        return _harden(response)
