"""The OptiGate Kids Dashboard (internal #174, the internal design notes):

  GET /kids                  the built Kids app (spa/dist/kids.html)
  GET /kids/manifest.webmanifest   what a browser needs to install it
  GET /kids/push-worker.js   the push-only worker, while alerts are on (internal #265)
  /kids/api/v1/...           the Kids app's JSON API
  /kids/api/v1/<key>/...     an integration folder's own (its kids_api.py)

Served at https://optigate.home through kids-tls, not on the admin port.
Unauthenticated like /watch: the caller is identified by source IP, and
every answer is about that device only. Nothing here changes what a
device may reach: asking a parent only marks a request for the Report.
A POST needs JSON plus the X-OptiGate-Kids header (no CORS preflight is
ever answered), and the site check is limited per device."""
from __future__ import annotations

from flask import Blueprint, Flask, Response, current_app, jsonify, redirect, request, send_from_directory

import integration_folders
import plain_number
import rate_limit
import spa_host
import integration_registry
import yt_urls
from household_origins import HouseholdOrigins
from integration_news import IntegrationNews
from kids_front import KidsFront
from services import youtube_watch
from services.approved_lists import ApprovedLists
from services.dns_list_check import FilterLists
from services.kid_home import KidDevice, KidHome, KidRequests, SiteAddress, SiteCheck
from services.kids_alerts import AlertSwitches, DeviceAlerts
from services.result import ServiceError
from services.web_push import PushEndpoint, PushKeys, PushRefused
from webapi import errors as api_errors
from webapi import payload
from webapi.context import RequestConnection

KIDS_HEADER = "X-OptiGate-Kids"

API_PREFIX = "/kids/api/v1"
KIDS_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    # MUI's Emotion engine injects <style> elements at runtime (as in spa_host.SPA_CSP).
    "style-src 'self' 'unsafe-inline'",
    # Pictures on "New for you" come only from the integrations' own hosts.
    " ".join(["img-src 'self' data:", *(f"https://{host}" for host in integration_registry.image_hosts())]),
    "font-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "manifest-src 'self'",
    # The push-only worker (internal #265); it never answers a request.
    "worker-src 'self'",
])
# The worker needs nothing: it fetches nothing and runs no other script.
WORKER_CSP = "default-src 'none'"


class InstallManifest:
    """The web app manifest that lets a browser install the Kids Dashboard
    to a home screen.

    The scope is the whole kids' origin, so the Watch page and the
    Troubleshooting Page open inside the installed app; the parents'
    dashboard is on another port, so it opens in the browser. There is no
    caching service worker: current Chrome and Safari install without one,
    and nothing a child sees is ever served from a cache. The one worker,
    for alerts (internal #265), has no fetch listener."""

    NAME = "OptiGate Kids"
    START = "/kids"
    SCOPE = "/"
    COLOR = "#2f6fed"
    BACKGROUND = "#ffffff"
    ICONS = (("/static/icons/icon-192.png", "192x192"), ("/static/icons/icon-512.png", "512x512"))
    CONTENT_TYPE = "application/manifest+json"

    def to_json(self) -> dict:
        return {
            "id": self.START,
            "name": self.NAME,
            "short_name": self.NAME,
            "description": "Your schedule, your services and what is blocked on this device.",
            "start_url": self.START,
            "scope": self.SCOPE,
            "display": "standalone",
            "theme_color": self.COLOR,
            "background_color": self.BACKGROUND,
            "icons": [{"src": src, "sizes": sizes, "type": "image/png", "purpose": "any"} for src, sizes in self.ICONS],
        }


# The checker answers anyone on the LAN: enough for a child trying sites,
# too few to copy a category's list out one name at a time.
CHECKS_PER_MINUTE = 20
_CHECK_LIMITER = rate_limit.RateLimiter(CHECKS_PER_MINUTE, 60)


class KidsPage:
    """The blueprint and its per-request database connection."""

    # An integration key or kind, and a channel, video or show id.
    MAX_KEY = 40
    MAX_TARGET = 200
    # Far past the last page of any approved list.
    MOST_PAGE_DIGITS = 6
    WORKER_DIR = "static/kids"
    WORKER_FILE = "push-worker.js"

    def blueprint(self) -> Blueprint:
        """A fresh Blueprint per app, like watch_page.create_blueprint()."""
        bp = Blueprint("kids", __name__)
        api_errors.install(bp)

        bp.before_request(self._refuse_unmarked_writes)
        bp.teardown_request(self._close)
        bp.add_url_rule("/kids", "kids_page", self._page)
        bp.add_url_rule(KidsFront.MANIFEST, "kids_manifest", self._manifest)
        bp.add_url_rule(KidsFront.PUSH_WORKER, "kids_push_worker", self._push_worker)
        bp.add_url_rule(API_PREFIX + "/home", "kids_home", self._home)
        bp.add_url_rule(API_PREFIX + "/alerts", "kids_alerts_add", self._alerts_add, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/alerts/remove", "kids_alerts_remove", self._alerts_remove,
                        methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/check", "kids_check", self._check, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/requests", "kids_requests", self._requests)
        bp.add_url_rule(API_PREFIX + "/requests", "kids_ask", self._ask, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/youtube/requests", "kids_ask_youtube", self._ask_youtube, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/news", "kids_news", self._news)
        bp.add_url_rule(API_PREFIX + "/news/seen", "kids_news_seen", self._news_seen, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/news/clear", "kids_news_clear", self._news_clear, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/approved", "kids_approved", self._approved)
        bp.add_url_rule(API_PREFIX + "/approved/<integration>/<kind>", "kids_approved_page", self._approved_page)
        bp.add_url_rule(API_PREFIX + "/approved/remove", "kids_approved_remove", self._approved_remove,
                        methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/approved/put-back", "kids_approved_put_back", self._approved_put_back,
                        methods=["POST"])
        for _name, folder in integration_folders.FOLDERS.modules("kids_api"):
            folder.register(bp)

        return bp

    _CONNECTION = RequestConnection("kids_conn")
    _conn = staticmethod(_CONNECTION.get)
    _close = staticmethod(_CONNECTION.close)

    @staticmethod
    def _refuse_unmarked_writes():
        if not request.path.startswith(API_PREFIX + "/") or request.method in ("GET", "HEAD"):
            return None

        if request.mimetype != "application/json" or request.headers.get(KIDS_HEADER) != "1":
            raise ServiceError("kids.bad_request", "This request isn't allowed.", status=403)

        return None

    @staticmethod
    def _harden(response: Response) -> Response:
        response.headers["Content-Security-Policy"] = KIDS_CSP
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _page(self):
        # The page lives on the kids' origin; the admin port leads there.
        if KidsFront().admin_front_passed_this_request():
            return redirect(HouseholdOrigins.for_household(self._conn()).kids + "/kids", code=302)

        dist = spa_host.spa_dist_dir(current_app)

        if not (dist / "kids.html").is_file():
            missing = Response("The Kids Dashboard isn't included in this build.", 503,
                               {"Content-Type": "text/plain; charset=utf-8"})
            return self._harden(missing)

        return self._harden(send_from_directory(dist, "kids.html"))

    def _manifest(self):
        response = jsonify(InstallManifest().to_json())
        response.headers["Content-Type"] = InstallManifest.CONTENT_TYPE

        return self._harden(response)

    def _push_worker(self):
        """404 while alerts are off for the household: as if never built."""
        if not AlertSwitches(self._conn()).household_on:
            return self._harden(Response("Not found", 404, {"Content-Type": "text/plain; charset=utf-8"}))

        response = send_from_directory(f"{current_app.root_path}/{self.WORKER_DIR}", self.WORKER_FILE,
                                       mimetype="text/javascript")
        response.headers["Content-Security-Policy"] = WORKER_CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-cache"

        return response

    def _home(self):
        response = jsonify(KidHome(self._conn(), request.remote_addr).to_json())

        return self._harden(response)

    def _alerts_add(self):
        """Stores a subscription for the device at the caller's address."""
        device = self._device()

        if not AlertSwitches(self._conn()).on_for(device.user_id):
            raise ServiceError("kids.alerts.off", "Alerts aren't on for you.", status=403)

        body = payload.json_body()
        keys = body.raw("keys")

        try:
            endpoint = PushEndpoint(body.text("endpoint", required=True, max_len=PushEndpoint.MAX_LENGTH))

            if not isinstance(keys, dict):
                raise PushRefused("no keys")

            push_keys = PushKeys(keys.get("p256dh"), keys.get("auth"))
        except PushRefused as exc:
            raise ServiceError("kids.alerts.refused", "This browser's alerts can't be used here.") from exc

        DeviceAlerts(self._conn(), device.row["id"]).add(endpoint, push_keys, body.flag("installed"), device.user_id)
        response = self._harden(jsonify({"ok": True}))
        response.status_code = 201

        return response

    def _alerts_remove(self):
        endpoint = payload.json_body().text("endpoint", required=True, max_len=PushEndpoint.MAX_LENGTH)
        DeviceAlerts(self._conn(), self._device().row["id"]).remove(endpoint)

        return self._harden(jsonify({"ok": True}))

    def _device(self) -> KidDevice:
        return request_device()

    def _kid_requests(self) -> KidRequests:
        return KidRequests(self._conn(), self._device(), request.remote_addr or "")

    def _check(self):
        client_ip = request.remote_addr or ""

        if not _CHECK_LIMITER.try_acquire(client_ip):
            raise ServiceError("kids.check.too_many", "That's a lot of checks. Wait a minute and try again.",
                               status=429)

        site = payload.json_body().text("site", required=True, max_len=SiteAddress.MAX_INPUT)
        lists = FilterLists(self._conn(), client_ip)
        answer = SiteCheck(self._conn(), self._device(), lists=lists).check(site)
        answer["ask"] = self._kid_requests().ask_state(answer)
        answer["youtube"] = self._linked_video(site, client_ip)

        return self._harden(jsonify(answer))

    def _youtube_viewer(self) -> youtube_watch.Viewer | None:
        """This device's YouTube viewer while Curated YouTube is on for its
        person and not blocked right now. Asking needs no certificate
        (owner decision 2026-10-29): watching still does."""
        viewer = youtube_watch.resolve_viewer(self._conn(), request.remote_addr)

        if viewer is None or not viewer.access.switched_on or viewer.blocked_now:
            return None

        return viewer

    def _linked_video(self, site: str, client_ip: str) -> dict | None:
        """The video a YouTube link is for, to ask for, or why it can't
        be: only for a person with Curated YouTube, None otherwise."""
        video_id = yt_urls.parse_video_input(site)
        viewer = self._youtube_viewer() if video_id else None

        if viewer is None:
            return None

        try:
            return {"video": youtube_watch.linked_video(self._conn(), viewer, video_id, ip=client_ip), "problem": None}
        except ServiceError as error:
            return {"video": None, "problem": {"code": error.code, "text": error.text, "params": error.params}}

    def _ask_youtube(self):
        """Asks for a video or its channel found by a pasted link."""
        viewer = self._youtube_viewer()

        if viewer is None:
            raise ServiceError("kids.youtube.off", "YouTube on the Watch page isn't turned on for you.", status=403)

        body = payload.json_body()
        notice = youtube_watch.create_request(
            self._conn(), viewer, body.choice("kind", ("video", "channel")),
            body.text("target_id", required=True, max_len=self.MAX_TARGET),
        )
        response = self._harden(jsonify({"notice": notice.to_json()}))
        response.status_code = 201

        return response

    def _requests(self):
        return self._harden(jsonify(self._kid_requests().to_json()))

    def _ask(self):
        """Asks for a recently blocked row (`log_id`) or a typed site
        (`site`)."""
        body = payload.json_body()
        log_id = body.raw("log_id")

        if isinstance(log_id, int) and not isinstance(log_id, bool):
            asked = self._kid_requests().ask_for_recent(log_id)
        else:
            site = body.text("site", required=True, max_len=SiteAddress.MAX_INPUT)
            asked = self._kid_requests().ask_for_site(site)

        response = self._harden(jsonify(asked))
        response.status_code = 201

        return response

    def _kid_news(self) -> IntegrationNews:
        return IntegrationNews(self._conn(), self._device().user_id)

    def _news(self):
        """The device's person's "New for you" list (internal #224)."""
        return self._harden(jsonify({"items": self._kid_news().items()}))

    def _news_seen(self):
        self._kid_news().mark_seen()

        return self._harden(jsonify({"ok": True}))

    def _news_clear(self):
        self._kid_news().clear()

        return self._harden(jsonify({"ok": True}))

    def _approved_lists(self) -> ApprovedLists:
        return ApprovedLists(self._conn(), self._device(), request.remote_addr or "")

    def _approved(self):
        """What is approved for the device's person, one section per
        integration (internal #226)."""
        return self._harden(jsonify({"sections": self._approved_lists().sections()}))

    def _approved_page(self, integration: str, kind: str):
        number = plain_number.parse(request.args.get("page", "0"), self.MOST_PAGE_DIGITS)
        number = 0 if number is None else number

        return self._harden(jsonify(self._approved_lists().page(integration, kind, number)))

    def _approved_change(self, change):
        body = payload.json_body()
        notice = change(
            body.text("integration", required=True, max_len=self.MAX_KEY),
            body.text("kind", required=True, max_len=self.MAX_KEY),
            body.text("target_id", required=True, max_len=self.MAX_TARGET),
        )

        return self._harden(jsonify({"notice": notice.to_json()}))

    def _approved_remove(self):
        return self._approved_change(self._approved_lists().remove)

    def _approved_put_back(self):
        return self._approved_change(self._approved_lists().put_back)


# For an integration folder's kids_api.py: its routes run under this
# blueprint, its guards and its connection.

def request_conn():
    return KidsPage._conn()


def request_device() -> KidDevice:
    """The device at the caller's address; 403 for one OptiGate doesn't know."""
    device = KidDevice.at(KidsPage._conn(), request.remote_addr)

    if device is None:
        raise ServiceError("kids.unknown_device", "OptiGate doesn't know this device yet.", status=403)

    return device


def harden(response: Response) -> Response:
    return KidsPage._harden(response)


def register(app: Flask) -> None:
    app.register_blueprint(KidsPage().blueprint())
