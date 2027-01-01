"""The kid-facing Watch page (the internal design notes,
the internal planning notes):

  GET /watch                  the built Watch app (spa/dist/watch.html)
  GET /watch/yt/<script>      OptiGate's copies of YouTube's IFrame API
  /watch/api/v1/...           the Watch app's JSON API

Each integration folder's watch.py adds its own routes under the API
prefix with register(bp) (common/integration_folders.py), using
request_conn(), request_viewer() and json_response() from here.

Served at https://optigate.home through kids-tls (internal #174), not on the
admin port. Unauthenticated like /blocked: the caller is identified by
source IP and only a Curated device gets content. Writes need JSON plus the
X-OptiGate-Watch header (no CORS preflight is ever answered)."""
from __future__ import annotations

from flask import Blueprint, Flask, Response, g, jsonify, redirect, request, send_from_directory

import integration_folders
import integration_registry
import plain_number
import spa_host
import watch_origin
from kids_front import KidsFront
from services import youtube_assets, youtube_watch
from services.result import ServiceError
from webapi import errors as api_errors
from webapi import payload
from webapi.context import RequestConnection

WATCH_HEADER = "X-OptiGate-Watch"
API_PREFIX = "/watch/api/v1"
# Far past the last page of any catalog; a longer number is page 0 (internal #463).
MOST_PAGE_DIGITS = 6
# The players and pictures of every integration watched here, from the
# registry: YouTube's are www.youtube-nocookie.com, i.ytimg.com and
# yt3.ggpht.com.
_PLAYERS = integration_registry.embedded()
WATCH_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    # MUI's Emotion engine injects <style> elements at runtime (as in spa_host.SPA_CSP).
    "style-src 'self' 'unsafe-inline'",
    " ".join(["img-src 'self' data:", *(f"https://{host}" for entry in _PLAYERS for host in entry.image_hosts)]),
    "font-src 'self' data:",
    "connect-src 'self'",
    " ".join(["frame-src", *(f"https://{entry.embed.host}" for entry in _PLAYERS)]),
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


_CONNECTION = RequestConnection("watch_conn")
request_conn = _CONNECTION.get


def request_viewer():
    if "watch_viewer" not in g:
        g.watch_viewer = youtube_watch.resolve_viewer(request_conn(), request.remote_addr)
    return g.watch_viewer


def _curated():
    return youtube_watch.require_curated(request_viewer())


def json_response(body, status: int = 200) -> Response:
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

    bp.teardown_request(_CONNECTION.close)

    @bp.get("/watch")
    def watch_page():
        # The page lives on the kids' origin (internal #174). Opened on the
        # admin port, an old bookmark leads there. 302: must stay reversible.
        if KidsFront().admin_front_passed_this_request():
            return redirect(watch_origin.canonical_watch_origin(request_conn()) + "/watch", code=302)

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
        body = youtube_assets.get(request_conn(), name)
        if body is None:
            return Response("YouTube's player couldn't be fetched.", 503, {"Content-Type": "text/plain; charset=utf-8"})
        response = Response(body, 200, {"Content-Type": "text/javascript; charset=utf-8",
                                        "Cache-Control": "no-cache"})
        return _harden(response)

    @bp.get(API_PREFIX + "/me")
    def watch_me():
        return json_response(youtube_watch.me(request_conn(), request_viewer(), request.host))

    @bp.get(API_PREFIX + "/catalog")
    def watch_catalog():
        return json_response(youtube_watch.catalog(request_conn(), _curated(), request.args.get("sort", "newest")))

    def _page() -> int:
        page = plain_number.parse(request.args.get("page", "0"), MOST_PAGE_DIGITS)
        return 0 if page is None else page

    def _sort() -> str:
        return request.args.get("sort", "newest")

    @bp.get(API_PREFIX + "/catalog/search")
    def watch_catalog_search():
        return json_response(youtube_watch.search_catalog(request_conn(), _curated(), request.args.get("q", ""), _page(), _sort()))

    @bp.get(API_PREFIX + "/catalog/videos/<name>")
    def watch_home_videos(name: str):
        return json_response(youtube_watch.home_videos(request_conn(), _curated(), name, _page(), _sort()))

    @bp.get(API_PREFIX + "/channels/<channel_id>")
    def watch_channel(channel_id: str):
        return json_response(youtube_watch.channel_videos(request_conn(), _curated(), channel_id, _page(), _sort(),
                                                          request.args.get("list", "videos")))

    @bp.get(API_PREFIX + "/channels/<channel_id>/summary")
    def watch_channel_summary(channel_id: str):
        return json_response(youtube_watch.channel_summary(request_conn(), _curated(), channel_id, _sort()))

    @bp.post(API_PREFIX + "/channels/<channel_id>/live-check")
    def watch_channel_live_check(channel_id: str):
        # A POST with a JSON body: it spends quota, so no other page can
        # set it off with a link or a form (internal #310).
        payload.json_body()
        return json_response(youtube_watch.live_streams(request_conn(), _curated(), channel_id))

    @bp.get(API_PREFIX + "/videos/<video_id>")
    def watch_video(video_id: str):
        return json_response(youtube_watch.video_status(request_conn(), _curated(), video_id))

    @bp.get(API_PREFIX + "/videos/<video_id>/problem")
    def watch_video_problem(video_id: str):
        return json_response(youtube_watch.video_problem(request_conn(), _curated(), video_id))

    @bp.get(API_PREFIX + "/videos/<video_id>/description")
    def watch_video_description(video_id: str):
        return json_response(youtube_watch.video_description(request_conn(), _curated(), video_id))

    @bp.post(API_PREFIX + "/youtube-search")
    def watch_youtube_search():
        body = payload.json_body()
        query = body.text("q", required=True, max_len=youtube_watch.MAX_QUERY_LEN)
        return json_response(youtube_watch.youtube_search(request_conn(), _curated(), query, ip=request.remote_addr))

    @bp.get(API_PREFIX + "/requests")
    def watch_requests():
        return json_response({"items": youtube_watch.list_requests(request_conn(), _curated())})

    @bp.post(API_PREFIX + "/requests")
    def watch_create_request():
        body = payload.json_body()
        notice = youtube_watch.create_request(
            request_conn(), _curated(), body.choice("kind", youtube_watch.REQUESTS.kinds),
            body.text("target_id", required=True, max_len=64),
        )
        return json_response({"notice": notice.to_json()}, 201)

    @bp.post(API_PREFIX + "/requests/<int:request_id>/cancel")
    def watch_cancel_request(request_id: int):
        payload.json_body()
        return json_response({"notice": youtube_watch.cancel_request(request_conn(), _curated(), request_id).to_json()})

    @bp.post(API_PREFIX + "/requests/<int:request_id>/dismiss")
    def watch_dismiss_request(request_id: int):
        payload.json_body()
        return json_response({"notice": youtube_watch.dismiss_request(request_conn(), _curated(), request_id).to_json()})

    @bp.post(API_PREFIX + "/requests/dismiss-answered")
    def watch_dismiss_answered():
        payload.json_body()
        return json_response({"notice": youtube_watch.dismiss_answered(request_conn(), _curated()).to_json()})

    @bp.post(API_PREFIX + "/favorites")
    def watch_favorite():
        body = payload.json_body()
        return json_response(youtube_watch.set_favorite(
            request_conn(), _curated(), body.text("video_id", required=True, max_len=16), body.flag("favorite")))

    @bp.post(API_PREFIX + "/removed")
    def watch_remove():
        body = payload.json_body()
        notice = youtube_watch.remove_from_page(
            request_conn(), _curated(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        )
        return json_response({"notice": notice.to_json()})

    @bp.post(API_PREFIX + "/removed/restore")
    def watch_put_back():
        body = payload.json_body()
        notice = youtube_watch.put_back(
            request_conn(), _curated(), body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=64),
        )
        return json_response({"notice": notice.to_json()})

    @bp.post(API_PREFIX + "/events")
    def watch_event():
        body = payload.json_body()
        raw = body.raw("position")
        position = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        youtube_watch.record_event(
            request_conn(), _curated(), body.text("video_id", required=True, max_len=16),
            body.choice("event", youtube_watch.EVENTS), position, ip=request.remote_addr,
        )
        return json_response({"ok": True})

    for _, module in integration_folders.FOLDERS.modules("watch"):
        module.register(bp)
    return bp


def _app() -> Flask:
    from flask import current_app

    return current_app  # type: ignore[return-value]


def register(app: Flask) -> None:
    app.register_blueprint(create_blueprint())
