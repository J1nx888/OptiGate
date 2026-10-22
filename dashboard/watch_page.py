"""The kid-facing Watch page (the internal design notes,
the internal planning notes):

  GET /watch                  the built Watch app (spa/dist/watch.html)
  GET /watch/yt/<script>      OptiGate's copies of YouTube's IFrame API
  /watch/api/v1/...           the Watch app's JSON API

Served at https://optigate.home through kids-tls (internal #174), not on the
admin port. Unauthenticated like /blocked: the caller is identified by
source IP and only a Curated device gets content. Writes need JSON plus the
X-OptiGate-Watch header (no CORS preflight is ever answered)."""
from __future__ import annotations

from flask import Blueprint, Flask, Response, g, jsonify, redirect, request, send_from_directory

import db
import spa_host
import yt_policy
from kids_front import KidsFront
from services import youtube_assets, youtube_watch
from services.result import ServiceError
from webapi import errors as api_errors
from webapi import payload

WATCH_HEADER = "X-OptiGate-Watch"
API_PREFIX = "/watch/api/v1"
WATCH_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    # MUI's Emotion engine injects <style> elements at runtime (as in spa_host.SPA_CSP).
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https://i.ytimg.com https://yt3.ggpht.com",
    "font-src 'self' data:",
    "connect-src 'self'",
    "frame-src https://www.youtube-nocookie.com",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


def _harden(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = WATCH_CSP
    # The embedded player must get our origin as its Referer (the proxy's
    # embed check, and YouTube's own error 153) -- not same-origin.
    response.headers["Referrer-Policy"] = "origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _conn():
    if "watch_conn" not in g:
        g.watch_conn = db.get_conn()
    return g.watch_conn


def _viewer():
    if "watch_viewer" not in g:
        g.watch_viewer = youtube_watch.resolve_viewer(_conn(), request.remote_addr)
    return g.watch_viewer


def _curated():
    return youtube_watch.require_curated(_viewer())


def _json(body, status: int = 200) -> Response:
    response = jsonify(body)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


def create_blueprint() -> Blueprint:
    """A fresh Blueprint per app, like webapi.create_api_blueprint() (tests
    reload dashboard.py, and Flask refuses to re-register a Blueprint)."""
    bp = Blueprint("watch", __name__)
    api_errors.install(bp)

    @bp.before_request
    def _guard():
        if not request.path.startswith(API_PREFIX + "/"):
            return None
        if request.method not in ("GET", "HEAD"):
            if request.mimetype != "application/json" or request.headers.get(WATCH_HEADER) != "1":
                raise ServiceError("watch.bad_request", "This request isn't allowed.", status=403)
        return None

    @bp.teardown_request
    def _close(_exc=None):
        connection = g.pop("watch_conn", None)
        if connection is not None:
            connection.close()

    @bp.get("/watch")
    def watch_page():
        # The page lives on the kids' origin (internal #174). Opened on the
        # admin port, an old bookmark leads there. 302: must stay reversible.
        if KidsFront().admin_front_passed_this_request():
            return redirect(yt_policy.canonical_watch_origin(_conn()) + "/watch", code=302)

        dist = spa_host.spa_dist_dir(_app())
        if not (dist / "watch.html").is_file():
            return _harden(Response("The Watch page isn't included in this build.", 503,
                                    {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}))
        response = send_from_directory(dist, "watch.html")
        response.headers["Cache-Control"] = "no-store"
        return _harden(response)

    @bp.get("/watch/yt/<name>")
    def watch_script(name: str):
        if name not in youtube_assets.NAMES:
            return Response("Not found", 404, {"Content-Type": "text/plain; charset=utf-8"})
        body = youtube_assets.get(_conn(), name)
        if body is None:
            return Response("YouTube's player couldn't be fetched.", 503, {"Content-Type": "text/plain; charset=utf-8"})
        response = Response(body, 200, {"Content-Type": "text/javascript; charset=utf-8",
                                        "Cache-Control": "no-cache"})
        return _harden(response)

    @bp.get(API_PREFIX + "/me")
    def watch_me():
        return _json(youtube_watch.me(_conn(), _viewer(), request.host))

    @bp.get(API_PREFIX + "/catalog")
    def watch_catalog():
        return _json(youtube_watch.catalog(_conn(), _curated(), request.args.get("sort", "newest")))

    def _page() -> int:
        page = request.args.get("page", "0")
        return int(page) if page.isdigit() else 0

    def _sort() -> str:
        return request.args.get("sort", "newest")

    @bp.get(API_PREFIX + "/catalog/search")
    def watch_catalog_search():
        return _json(youtube_watch.search_catalog(_conn(), _curated(), request.args.get("q", ""), _page(), _sort()))

    @bp.get(API_PREFIX + "/catalog/videos/<name>")
    def watch_home_videos(name: str):
        return _json(youtube_watch.home_videos(_conn(), _curated(), name, _page(), _sort()))

    @bp.get(API_PREFIX + "/channels/<channel_id>")
    def watch_channel(channel_id: str):
        return _json(youtube_watch.channel_videos(_conn(), _curated(), channel_id, _page(), _sort()))

    @bp.get(API_PREFIX + "/videos/<video_id>")
    def watch_video(video_id: str):
        return _json(youtube_watch.video_status(_conn(), _curated(), video_id))

    @bp.get(API_PREFIX + "/videos/<video_id>/description")
    def watch_video_description(video_id: str):
        return _json(youtube_watch.video_description(_conn(), _curated(), video_id))

    @bp.post(API_PREFIX + "/youtube-search")
    def watch_youtube_search():
        body = payload.json_body()
        query = body.text("q", required=True, max_len=youtube_watch.MAX_QUERY_LEN)
        return _json(youtube_watch.youtube_search(_conn(), _curated(), query, ip=request.remote_addr))

    @bp.get(API_PREFIX + "/requests")
    def watch_requests():
        return _json({"items": youtube_watch.list_requests(_conn(), _curated())})

    @bp.post(API_PREFIX + "/requests")
    def watch_create_request():
        body = payload.json_body()
        notice = youtube_watch.create_request(
            _conn(), _curated(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        )
        return _json({"notice": notice.to_json()}, 201)

    @bp.post(API_PREFIX + "/requests/<int:request_id>/cancel")
    def watch_cancel_request(request_id: int):
        payload.json_body()
        return _json({"notice": youtube_watch.cancel_request(_conn(), _curated(), request_id).to_json()})

    @bp.post(API_PREFIX + "/requests/<int:request_id>/dismiss")
    def watch_dismiss_request(request_id: int):
        payload.json_body()
        return _json({"notice": youtube_watch.dismiss_request(_conn(), _curated(), request_id).to_json()})

    @bp.post(API_PREFIX + "/requests/dismiss-answered")
    def watch_dismiss_answered():
        payload.json_body()
        return _json({"notice": youtube_watch.dismiss_answered(_conn(), _curated()).to_json()})

    @bp.post(API_PREFIX + "/favorites")
    def watch_favorite():
        body = payload.json_body()
        return _json(youtube_watch.set_favorite(
            _conn(), _curated(), body.text("video_id", required=True, max_len=16), body.flag("favorite")))

    @bp.post(API_PREFIX + "/removed")
    def watch_remove():
        body = payload.json_body()
        notice = youtube_watch.remove_from_page(
            _conn(), _curated(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        )
        return _json({"notice": notice.to_json()})

    @bp.post(API_PREFIX + "/removed/restore")
    def watch_put_back():
        body = payload.json_body()
        notice = youtube_watch.put_back(
            _conn(), _curated(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        )
        return _json({"notice": notice.to_json()})

    @bp.post(API_PREFIX + "/events")
    def watch_event():
        body = payload.json_body()
        raw = body.raw("position")
        position = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        youtube_watch.record_event(
            _conn(), _curated(), body.text("video_id", required=True, max_len=16),
            body.choice("event", youtube_watch.EVENTS), position, ip=request.remote_addr,
        )
        return _json({"ok": True})

    return bp


def _app() -> Flask:
    from flask import current_app

    return current_app  # type: ignore[return-value]


def register(app: Flask) -> None:
    app.register_blueprint(create_blueprint())
