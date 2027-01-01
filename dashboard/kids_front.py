"""The kids' front (internal #174): which of the dashboard's paths are reachable
at https://optigate.home on port 443.

kids-tls (dashboard-tls/kids.cfg) passes only these paths on and marks
each request it passes; dashboard-tls marks the admin port's requests.
A client cannot set the mark: both fronts replace it. The dashboard
checks the mark again here, so an admin route stays unreachable on 443
even if the front's own list is edited badly.

tests/test_kids_front.py keeps kids.cfg's list equal to this one.
"""
from __future__ import annotations

from flask import Flask, Response, request


class KidsFront:
    HEADER = "X-OptiGate-Front"
    KIDS = "kids"
    ADMIN = "admin"

    PAGES = ("/kids", "/watch")
    # What a browser fetches to install the Kids Dashboard as an app.
    MANIFEST = "/kids/manifest.webmanifest"
    # The push-only worker for alerts on the child's device (internal #265).
    PUSH_WORKER = "/kids/push-worker.js"
    # The page Squid sends a device to when it refuses a request, its
    # "Request approval" button, and the certificate download (internal #209).
    BLOCKED = "/blocked"
    REQUEST_APPROVAL = "/blocked/request-approval"
    CA_CERT = "/ca-cert"
    EXACT = PAGES + (MANIFEST, PUSH_WORKER, BLOCKED, REQUEST_APPROVAL, CA_CERT)
    # The OptiGate app on a managed phone (internal #214 Phase 2, managed_api.py).
    PREFIXES = ("/kids/api/v1/", "/watch/api/v1/", "/watch/yt/", "/app/assets/", "/static/icons/", "/managed/api/v1/")
    # No sign-in guards these paths, so any device can send them a body. The OptiGate app's largest is a
    # 256 KB part of a photo or video (services/safety_media.PART_BYTES); both fronts refuse more than this
    # before the dashboard reads it (internal #463).
    MAX_BODY_BYTES = 1024 * 1024

    def allows(self, path: str) -> bool:
        return path in self.EXACT or path.startswith(self.PREFIXES)

    def passed_this_request(self) -> bool:
        return request.headers.get(self.HEADER) == self.KIDS

    def admin_front_passed_this_request(self) -> bool:
        return request.headers.get(self.HEADER) == self.ADMIN

    def guard(self, app: Flask) -> None:
        """Must be the app's first before_request, ahead of every route's
        own checks."""

        @app.before_request
        def _only_kids_paths_on_the_kids_front():
            if self.passed_this_request() and not self.allows(request.path):
                return Response("Not found", 404, {"Content-Type": "text/plain; charset=utf-8"})

            if self.allows(request.path):
                request.max_content_length = self.MAX_BODY_BYTES

            return None
