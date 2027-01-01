#!/usr/bin/env python3
"""A tiny, dependency-free HTTP server for the DNS-side friendly
block page.

Why this is a SEPARATE server from the main Flask dashboard, and why
it only ever helps for plain HTTP:

The OptiGate DNS App answers a hard-denied name with this machine's
LAN IP (policy.json's block_page_ip)
instead of the default 0.0.0.0. A browser that was told "crunchyroll.com
is at <this box>" then connects here directly, on whatever port it
wanted -- port 80 for a plain `http://` request, port 443 for
`https://`. This server exists specifically to catch the port-80 case
and answer with a real page; there's no equivalent for port 443 for a
blocked domain, and there deliberately never will be: the ONLY way to terminate TLS
for an arbitrary domain a browser trusts is a certificate that domain's
real CA issued, or one the DEVICE has already been told to trust -- and
non-bump devices are, BY DESIGN, never asked to trust this project's own
SSL-Bump CA (`proxy/squid.conf.template`'s whole reason to exist is
giving that trust ONLY to devices an admin deliberately opted in).
Terminating TLS here anyway would show every non-bump device a
"your connection is not private" certificate warning for every hard-
denied HTTPS domain -- objectively worse than today's plain connection
failure (see the Settings page's block-page choice, `block_page_mode` in
dashboard/services/settings_filtering.py, which defaults Squid's own
equivalent choice to "just fail the connection" for exactly this reason). So: a blocked domain on port 443
is refused during the TLS handshake, before any certificate is shown.
Port 80 gets a real page.

The one name answered on port 443 is OptiGate's own (optigate.home):
kids-tls (dashboard-tls/kids.cfg, internal #174) owns that port, refuses a
handshake for any other name, and passes everything but the kids' app
paths to `start_behind_front()` here, on the loopback address.

Deliberately NOT the same Flask `/blocked` route the Squid path uses:
that route correlates against a recent `access_log` row from the same
client IP (internal #71) written within the last 30 s, which this server doesn't
need -- it already has the one piece of context that matters, directly
from the request itself: the `Host` header IS the blocked domain, no
correlation required. Deliberately still no "Request approval" flow
here (unlike /blocked) -- that would need a reactive UI wired to this
specific write path.

This module writes to access_log itself (see `_respond()` below), so an
DNS-side block -- including splice-tier enforcement from
`controller/dns_rules.py`'s `DomainDenyRules` -- is visible
on the Report page like any other block. Identity is resolved the same
way the Squid helpers do (`common/device_identity.py`'s
`resolve_device()`/`resolve_user_for_device()`), from the requesting
socket's own address -- this server sees the real LAN client IP
directly (no `%>a`-style macro needed, it's a plain HTTP server), so no
proxy-specific translation is required.
"""
from __future__ import annotations

import html
import logging
import ipaddress
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import db
from ca_download import CaDownload
from dns_layout import MAX_NAME_LENGTH
import device_identity
import dns_report_sync
import logging_util
from household_origins import HouseholdOrigins
from kids_front import KidsFront
from landing_page import LandingPage
from rate_limit import RateLimiter
from services.kid_home import KidsDashboardLink

log = logging.getLogger("dashboard.block_page_server")

_PAGE_TEMPLATE = """\
<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Blocked</title>
<style>
:root{{color-scheme:light dark;}}
body{{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:28rem;margin:4rem auto;
padding:0 1.25rem;text-align:center;color:#1e293b;}}
@media (prefers-color-scheme:dark){{body{{color:#e5eaf3;}}}}
.icon{{width:56px;height:56px;border-radius:16px;background:#2f6fed;display:inline-flex;
align-items:center;justify-content:center;margin-bottom:1rem;}}
h1{{font-size:1.15rem;margin:0 0 .5rem;}}
p{{font-size:.92rem;opacity:.75;}}
code{{opacity:.6;}}
</style></head><body>
<div class='icon'>
<svg width='28' height='28' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2.2'
stroke-linecap='round' stroke-linejoin='round'><path d='M12 3l8 3.5v5.2c0 4.7-3.2 8.6-8 9.8
-4.8-1.2-8-5.1-8-9.8V6.5L12 3z'/></svg>
</div>
<h1>This site isn't approved.</h1>
<p>Ask a parent to check the dashboard if you think this should be allowed.</p>
<p><code>{host}</code></p>
{kids}
</body></html>
"""

# For a device the household knows (internal #210). This page is plain HTTP and
# is shown to devices that may not trust OptiGate's certificate yet, so
# the Troubleshooting Page, which has the certificate help, is offered
# beside the HTTPS link.
_KIDS_LINK = """\
<p><a href='{kids_url}'>Open the Kids Dashboard</a> to see why and ask a parent.</p>
<p>Security warning? <a href='{help_url}'>Open the Troubleshooting Page</a>.</p>"""

# How many Activity rows one address may add here: a device can ask for any
# number of made-up names under a blocked site (internal #823). A real one adds a
# handful a day.
MAX_ROWS_PER_WINDOW = 100
ROWS_WINDOW_SECONDS = 60 * 60


class _BlockPageHandler(BaseHTTPRequestHandler):
    rows_added = RateLimiter(MAX_ROWS_PER_WINDOW, ROWS_WINDOW_SECONDS)

    # Reachable by any LAN device; without a timeout an idle connection
    # held its thread forever (internal #80).
    timeout = 15

    # The landing page leaves out its certificate help over HTTPS.
    secure = False
    # BaseHTTPRequestHandler logs every request to stderr via
    # log_message() by default -- redirect through the logging module
    # instead, matching the rest of this project's logging setup,
    # rather than raw prints from a stdlib class.
    def log_message(self, format: str, *args) -> None:  # noqa: A002 -- matches stdlib's own signature
        log.info("%s - %s", self.address_string(), format % args)

    def _client_ip(self) -> str:
        return self.client_address[0]

    def _requested_path(self) -> str | None:
        """The path asked for; None when the request's address is malformed."""
        try:
            return urlsplit(self.path).path
        except ValueError:
            return None

    def _log_block(self, host: str) -> None:
        """Record this hit in access_log, same as the Squid helpers do --
        see this module's own docstring for why. A fresh connection per
        request (this is a low-traffic, one-off HTTP server, not a
        long-lived process with a pooled connection) -- same pattern
        captive_portal_server.py already uses for the same reason."""
        # Longer than any DNS name, so no lookup led here: a Host header someone made up.
        if len(host) > MAX_NAME_LENGTH or not self.rows_added.try_acquire(self._client_ip()):
            return

        conn = None
        added = False
        try:
            conn = db.get_conn()
            # Only a host OptiGate itself blocks is a real "blocked" row
            # (internal #121). Anything reaching port 80 used to be logged as an
            # approvable dns_tier_denied row -- a parent typing the box's
            # own address, port scanners, arbitrary Host headers.
            if not dns_report_sync.ManagedHardDeny(conn).covers(host):
                return
            device = device_identity.resolve_device(conn, self._client_ip())
            user = device_identity.resolve_user_for_device(conn, device) if device is not None else None
            user_id, username, device_id = device_identity.log_identity_fields(device, user)
            added = logging_util.log_access(
                conn, user_id=user_id, username=username, domain=host, path=None,
                allowed=False, reason="dns_tier_denied", device_id=device_id,
                ip_address=self._client_ip(),
            )
            conn.commit()
        except Exception:
            # Best-effort: a DB hiccup here (including db.get_conn() itself
            # failing) should never take down the actual block page a kid
            # is looking at -- log and move on, same "never let logging
            # break the real response" posture logging_util's own callers
            # already have (they're allowed to raise, but this server has
            # no equivalent of Squid retrying the whole connection on a
            # helper failure).
            log.warning("failed to log block-page hit for %s", host, exc_info=True)
        finally:
            if not added:
                self.rows_added.release(self._client_ip())
            if conn is not None:
                conn.close()

    def _kids_link(self, host: str, optigate_host: str | None) -> str:
        """The Kids Dashboard link for a recognized device, or nothing.
        Never fails the page."""
        if not optigate_host:
            return ""

        conn = None
        try:
            conn = db.get_conn()
            link = KidsDashboardLink.for_client(conn, self._client_ip(), host)
        except Exception:
            log.warning("failed to build the Kids Dashboard link", exc_info=True)
            return ""
        finally:
            if conn is not None:
                conn.close()

        if link is None:
            return ""

        return _KIDS_LINK.format(kids_url=html.escape(link.url), help_url=html.escape(f"http://{optigate_host}/"))

    def _landing_page(self, hostname: str) -> LandingPage:
        """The optigate.home landing page (landing_page.py) for the
        caller. A lookup failure still answers, with just the address:
        this is the page someone opens when something is wrong."""
        client_ip = self._client_ip()
        page = LandingPage.unrecognized(hostname, client_ip, self.secure)
        conn = None

        try:
            conn = db.get_conn()
            page = LandingPage.for_client(conn, client_ip, secure=self.secure)
        except Exception:
            log.warning("failed to resolve device identity for optigate page (%s)", client_ip, exc_info=True)
        finally:
            if conn is not None:
                conn.close()

        return page

    def _respond_device_info(self, hostname: str, send_body: bool = True) -> None:
        self._send_landing_page(self._landing_page(hostname), send_body)

    def _send_landing_page(self, page: LandingPage, send_body: bool = True) -> None:
        body = page.html().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def _respond(self, send_body: bool = True) -> None:
        host = self.headers.get("Host", "this site")
        # Strip a trailing :port from the Host header -- browsers
        # include it for a non-default port, but showing "site.com:80"
        # to a kid asking a parent about it is just noise.
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host

        optigate_host = None
        try:
            conn = db.get_conn()
            try:
                optigate_host = db.optigate_hostname(conn)
            finally:
                conn.close()
        except Exception:
            # Same "never let a lookup failure break the real response"
            # posture as everywhere else in this handler -- falls back to
            # the ordinary blocked-page response below.
            log.warning("failed to read optigate hostname setting", exc_info=True)
        if self._is_this_box(host, optigate_host) and self._requested_path() == CaDownload.PATH:
            self._send_certificate(send_body)
            return

        if optigate_host and host.lower() == optigate_host.lower():
            if self._redirect_to_the_kids_app(optigate_host):
                return

            self._respond_device_info(optigate_host, send_body=send_body)
            return

        # A paused or locked-out device has every name answered with this
        # box (controller/dns_rules.py, HeldDeviceRules), so whatever
        # site it asked for, the answer is why nothing works: not that
        # this one site is blocked.
        page = self._landing_page(optigate_host) if optigate_host else None
        if page is not None and page.internet_off:
            self._send_landing_page(page, send_body)
            return

        self._log_block(host)
        # html.escape(host): `host` is raw client-supplied Host header
        # data -- must be escaped here to avoid a reflected-XSS vector.
        body = _PAGE_TEMPLATE.format(
            host=html.escape(host), kids=self._kids_link(host, optigate_host)).encode("utf-8")
        self.send_response(403)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    @staticmethod
    def _is_this_box(host: str, optigate_host: str | None) -> bool:
        """OptiGate's own name, or an address. A blocked site's name
        also leads here, and its /ca-cert is not ours to answer."""
        if optigate_host and host.lower() == optigate_host.lower():
            return True

        try:
            ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            return False

        return True

    def _send_certificate(self, send_body: bool = True) -> None:
        """The certificate over plain http (internal #209): a device needs it
        before it can trust any HTTPS page of OptiGate's."""
        body = CaDownload().body()
        found = body is not None

        if not found:
            body = CaDownload.MISSING.encode("utf-8")

        self.send_response(200 if found else 404)
        self.send_header("Content-Type", CaDownload.CONTENT_TYPE if found else "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")

        if found:
            self.send_header("Content-Disposition", f"attachment; filename={CaDownload.FILENAME}")

        self.end_headers()

        if send_body:
            self.wfile.write(body)

    def _redirect_to_the_kids_app(self, hostname: str) -> bool:
        """The Kids Dashboard and the Watch page are HTTPS only: over
        plain http their addresses lead to the HTTPS ones."""
        path = self._requested_path()

        if path not in KidsFront.PAGES:
            return False

        self.send_response(302)
        self.send_header("Location", HouseholdOrigins(hostname).kids + path)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def do_GET(self) -> None:  # noqa: N802 -- BaseHTTPRequestHandler's own naming convention
        self._respond()

    def do_HEAD(self) -> None:  # noqa: N802
        # A HEAD response must carry only the headers a GET would send,
        # not the body.
        self._respond(send_body=False)

    def do_POST(self) -> None:  # noqa: N802
        self._respond()


def start(host: str = "0.0.0.0", port: int = 80) -> ThreadingHTTPServer:
    """Starts the block-page server on its own background thread and
    returns the live server object -- call `.shutdown()` on it to stop.
    `ThreadingHTTPServer` (not the single-threaded `HTTPServer`) so one
    slow/hanging client can't block every other device's request --
    traffic here is expected to be rare, but a household has more than
    one device.
    """
    server = ThreadingHTTPServer((host, port), _BlockPageHandler)
    thread = threading.Thread(target=server.serve_forever, name="block-page-server", daemon=True)
    thread.start()
    return server


def _optigate_hostname() -> str:
    """The household's address; the default one when the database can't be
    read, so the landing page still answers (internal #463)."""
    try:
        conn = db.get_conn()
        try:
            return db.optigate_hostname(conn)
        finally:
            conn.close()
    except Exception:
        log.warning("failed to read the household address for the landing page", exc_info=True)
        return f"{db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX}{db.OPTIGATE_HOSTNAME_SUFFIX}"


# kids-tls reaches the landing page here (dashboard-tls/kids.cfg).
LANDING_FRONT_PORT = 8789


class _LandingBehindFrontHandler(_BlockPageHandler):
    """https://optigate.home as kids-tls passes it on: the landing page
    and nothing else."""

    secure = True

    def _client_ip(self) -> str:
        # kids-tls replaces whatever a client sent under this name. Only
        # this box can connect here, as with the dashboard's own port.
        forwarded = self.headers.get("X-Forwarded-For", "").strip()

        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            return self.client_address[0]

    def _respond(self, send_body: bool = True) -> None:
        self._respond_device_info(_optigate_hostname(), send_body=send_body)


def start_behind_front(host: str = "127.0.0.1", port: int = LANDING_FRONT_PORT) -> ThreadingHTTPServer:
    """Starts the landing page kids-tls serves at https://optigate.home
    (internal #153, internal #174) on its own background thread; `.shutdown()` stops
    it. Loopback only: its client address comes from a header."""
    server = ThreadingHTTPServer((host, port), _LandingBehindFrontHandler)
    thread = threading.Thread(target=server.serve_forever, name="landing-front-server", daemon=True)
    thread.start()
    return server
