#!/usr/bin/env python3
"""Web dashboard for OptiGate (formerly "parental proxy v2").

Since the internal planning notes this module is only the host: the admin interface is
the single-page app in spa/ (served at /app/ by spa_host.py) and the JSON
API it calls (webapi/, /api/v1), with the rules in services/. What lives
here: the app and its security headers, the Origin check, the public
routes (the kid-facing /blocked page, /ca-cert, /sw.js), the redirects
that keep old classic-interface bookmarks working, bootstrap, and main().

Auth: the API's own session sign-in (webapi/auth_routes.py, admin_sessions.py)
against the admin credentials stored in `settings` (bootstrapped once from
DASHBOARD_USER/DASHBOARD_PASSWORD on first run, editable from Settings
afterward). /ca-cert is deliberately unauthenticated -- it's a public
certificate, not a secret, and every client device needs to fetch it.
"""
from __future__ import annotations

import io
import logging
import os
import secrets
import select
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, redirect, render_template_string, request, send_file, url_for

sys.path.insert(0, str(Path(__file__).parent))

import admin_sessions
import auth
import category_catalog_sync
import dashboard_tls
import db
import diagnostic_poller_status
import nic_live_recorder
import host_tuning_status
import device_performance
import ipv6_watch
import alert_sender
import safety_sweep
import safety_transcriber
import schedule_coverage
import spa_host
from kids_front import KidsFront
from ca_download import CaDownload
from household_origins import HouseholdOrigins
import system_events
import kids_page
import managed_api
import watch_page
import webapi
from services.kid_home import AskLimits, KidsDashboardLink
from services.managed_app import UPLOAD_LIMIT_BYTES
from services.phone_wake import PhoneWake
from services.recent_denials import RecentDenials
from services.report import UNAPPROVABLE_REASONS, block_page_text
from services.result import ServiceError
from services.settings_accounts import StartupSecrets
from services.settings_ca import CaPaths, CaStore
from services import ui_links
from webapi import context as api_context
from webapi import errors as api_errors
from webapi.sign_in_limits import AdminSignInLimits
from webapi.stored_id import StoredIdConverter

CA_CERT_PATH = CaDownload().file
# Not independently configurable via its own env var in docker-compose.yml
# today (only OG_CA_CERT_PATH is wired up there) -- derived from
# OG_CA_CERT_PATH's own directory so the two stay colocated the same way
# proxy/entrypoint.sh's SSL_DIR already colocates them, but still
# independently overridable (e.g. for a test that wants both paths under
# one throwaway tmp_path without depending on this derivation).
CA_KEY_PATH = Path(os.environ.get("OG_CA_KEY_PATH", str(CA_CERT_PATH.parent / "ca_key.pem")))

log = logging.getLogger("dashboard")

app = Flask(__name__)
app.url_map.converters["int"] = StoredIdConverter
# The largest request body an admin route takes, a filter list's own rules
# (services/filter_lists.RULES_MAX_KIB) with room to spare. The restore and
# app upload routes raise their own; the kids' paths lower it
# (kids_front.py). dashboard-tls refuses more before the app reads it
# (internal #463).
ADMIN_MAX_BODY_BYTES = 8 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = ADMIN_MAX_BODY_BYTES

# First, ahead of every other check: nothing but the kids' paths answers
# a request that came in through port 443.
KidsFront().guard(app)


def _origin_host(value: str) -> str | None:
    """The host and port of an Origin or Referer header; None for a malformed one."""
    try:
        return urlparse(value).netloc
    except ValueError:
        return None


@app.before_request
def _reject_cross_origin_writes():
    """Lightweight CSRF guard, the outer layer in front of the API's own
    (a SameSite=Strict session cookie and the X-CSRF-Token header,
    webapi/guards.py). Browsers always send an Origin header on a
    cross-site write; reject any whose Origin (or, failing that, Referer)
    host isn't this dashboard. A request carrying neither header is a
    non-browser client (curl, a script) with no ambient credentials to
    abuse, so it's allowed through. Also covers /blocked/request-approval,
    the one public form."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    for header in ("Origin", "Referer"):
        value = request.headers.get(header)
        if value:
            if _origin_host(value) != request.host:
                return Response("Cross-origin request blocked.", 403)
            return None
    return None


@app.after_request
def _no_store_html(resp):
    """Every HTML page (the admin app's index.html, /blocked) must always
    come fresh from the server -- this is an admin tool that shows a
    child's live allow/block state, and a browser serving a
    heuristically-cached copy is actively misleading (same reasoning as
    sw.js's comment). Scoped to text/html so CSS/JS/JSON/CSV/image
    responses keep their own caching."""
    ctype = resp.headers.get("Content-Type", "")
    if ctype.startswith("text/html"):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
    # No page of this app may be framed by another site (internal #74): clicks
    # inside a frame are same-origin, so neither the Origin check nor the
    # CSRF header could stop a page the parent visits from steering the
    # signed-in admin app (or a child's Request approval button).
    resp.headers["X-Frame-Options"] = "DENY"
    # A route that set its own, stricter policy (spa_host.py) keeps it; it
    # includes frame-ancestors 'none' too (internal #74).
    resp.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    return resp


def get_db():
    # Schema init/migration happens once at import time (see
    # bootstrap_admin() near the bottom of this file), not here -- the
    # schema is a property of the database file, not of any one
    # connection, so it doesn't need re-establishing on every request.
    return db.get_conn(durable=True)


# ==========================================================
# ADMIN AUTH (DB-backed, bootstrapped from env on first run)
# ==========================================================

def bootstrap_admin() -> None:
    conn = get_db()
    try:
        env_user = os.environ.get("DASHBOARD_USER")
        env_pass = os.environ.get("DASHBOARD_PASSWORD")
        if db.get_setting(conn, "admin_username") is None:
            db.set_setting(conn, "admin_username", env_user or "admin")
        if db.get_setting(conn, "admin_password_hash") is None:
            if env_pass:
                db.set_setting(conn, "admin_password_hash", auth.hash_password(env_pass))
            else:
                generated = secrets.token_urlsafe(12)
                db.set_setting(conn, "admin_password_hash", auth.hash_password(generated))
                username = db.get_setting(conn, "admin_username")
                print(
                    "\n" + "=" * 64
                    + "\n  No DASHBOARD_PASSWORD was set. Generated an admin login:\n"
                    + f"    username: {username}\n"
                    + f"    password: {generated}\n"
                    + "  Change it from the Settings page after logging in.\n"
                    + "=" * 64 + "\n",
                    file=sys.stderr, flush=True,
                )
        db.set_setting_if_absent(conn, "local_network", os.environ.get("LOCAL_NETWORK", "192.168.1.0/24"))
        # Default IANA time zone new schedules are created with -- each
        # schedule still stores its OWN time_zone once created (see
        # common/db.py's schedules table comment), so changing this later
        # never silently moves an existing schedule's meaning. Deliberately
        # NOT seeded with a hardcoded "UTC" fallback here -- this runs at
        # container boot, with no browser/request in scope to detect a real
        # time zone from, so hardcoding UTC would always win over the
        # Settings page's own browser-side auto-detect (useDetectedTimeZone.ts,
        # keyed on the API's household_time_zone_unset) the first time an
        # admin loads it. Left absent unless HOUSEHOLD_TIME_ZONE is
        # explicitly set in .env; the services' own get_setting(..., "UTC")
        # fallback keeps new-schedule-creation safe before any admin
        # visits Settings.
        if os.environ.get("HOUSEHOLD_TIME_ZONE"):
            db.set_setting_if_absent(conn, "household_time_zone", os.environ["HOUSEHOLD_TIME_ZONE"])
        # SafeSearch/Restricted Mode defaults OFF -- an admin opts in
        # explicitly from Settings, since this changes real search-engine
        # behavior network-wide the moment it's turned on (see
        # controller/dns_policy.py PolicyCompiler._safesearch()).
        db.set_setting_if_absent(conn, "safesearch_enabled", "0")
        # ARP-poisoning stall diagnostic tracking (controller/
        # arp_stall_detector.py, OptiGate#25) defaults ON -- idle/asleep
        # devices don't false-positive on it (the metric is "did
        # arp-worker attempt the send," not "is the device active"), so
        # there's no reason to make an admin remember to enable it
        # before a real occurrence happens. Pausable live from Settings
        # without a container restart.
        db.set_setting_if_absent(conn, "arp_stall_detector_enabled", "1")
        # Masquerading intercepted LAN->WAN traffic (nftables-manager's
        # postrouting rule) changes what the upstream router sees, so it
        # is strictly opt-in: default OFF, enabled from Settings > Network.
        db.set_setting_if_absent(conn, "snat_enabled", "0")
        conn.commit()
    finally:
        conn.close()


# Rate-limits the admin sign-in (POST /api/v1/auth/login, through Deps
# below) and every admin-password re-check against brute-force guessing.
# Separate from captive_portal_server.py's own limiters, deliberately: a
# flood against one surface should never exhaust the other's budget.
_ADMIN_SIGN_IN_LIMITS = AdminSignInLimits.standard()

# Caps how much of an attacker-controlled username this module will ever
# write into system_events.message -- see captive_portal_server.py's own
# identical constant/reasoning for why.
_LOGGED_USERNAME_MAX_LEN = 100


def _log_failed_admin_login(client_ip: str, username: str) -> None:
    """Dashboard-visible Events-page row for a failed admin login,
    alongside (not instead of) the API's own log.warning call -- same "layer, don't replace" principle
    common/system_events.py's own docstring already established.  Never
    logs the attempted password, only the username and source IP."""
    truncated = username[:_LOGGED_USERNAME_MAX_LEN]
    conn = get_db()
    try:
        system_events.log_event(
            conn, "dashboard_admin_login", "error",
            f"Failed admin login attempt from {client_ip} (username: {truncated!r})",
        )
    finally:
        conn.close()


# ==========================================================
# PUBLIC ROUTES (unauthenticated): service worker, CA cert, block page
# ==========================================================

@app.route("/sw.js")
def service_worker():
    # Served from root (not /static/sw.js) so its default scope is the whole
    # app -- a service worker can only control paths at or below where it's
    # served from, and it needs to control every dashboard page, not just
    # /static/ assets.
    resp = send_file(Path(app.static_folder) / "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route(CaDownload.PATH)
def ca_cert():
    certificate = CaDownload(CA_CERT_PATH).body()
    if certificate is None:
        return Response(CaDownload.MISSING, 404)
    return send_file(
        io.BytesIO(certificate), mimetype=CaDownload.CONTENT_TYPE,
        as_attachment=True, download_name=CaDownload.FILENAME,
    )


BLOCKED_BODY = """
<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Blocked</title>
<style>
:root{color-scheme:light dark;}
body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:28rem;margin:4rem auto;
padding:0 1.25rem;text-align:center;color:#1e293b;}
@media (prefers-color-scheme:dark){body{color:#e5eaf3;}}
.icon{width:56px;height:56px;border-radius:16px;background:#2f6fed;display:inline-flex;
align-items:center;justify-content:center;margin-bottom:1rem;}
h1{font-size:1.15rem;margin:0 0 .5rem;}
p{font-size:.92rem;opacity:.75;}
button{margin-top:1.25rem;padding:.6rem 1.4rem;border-radius:8px;border:none;background:#2f6fed;
color:#fff;font-size:.92rem;font-weight:600;cursor:pointer;font-family:inherit;}
.sent{margin-top:1.25rem;font-size:.88rem;color:#15803d;font-weight:600;}
.refused{margin-top:1.25rem;font-size:.88rem;font-weight:600;opacity:1;}
.kids{margin-top:1.75rem;}
</style></head><body>
<div class='icon'>
<svg width='28' height='28' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2.2'
stroke-linecap='round' stroke-linejoin='round'><path d='M12 3l8 3.5v5.2c0 4.7-3.2 8.6-8 9.8
-4.8-1.2-8-5.1-8-9.8V6.5L12 3z'/></svg>
</div>
{% if page_text %}
<h1>{{ page_text[0] }}</h1>
<p>{{ page_text[1] }}</p>
{% else %}
<h1>This site or show isn't approved.</h1>
<p>Ask a parent to check the dashboard if you think this should be allowed.</p>
{% endif %}
{% if row and row.approval_requested_at %}
<p class="sent">Request sent -- a parent will see this on the dashboard.</p>
{% elif refusal %}
<p class="refused">{{ refusal }}</p>
{% elif row and can_ask %}
<form method="post" action="{{ url_for('request_approval') }}">
  <input type="hidden" name="log_id" value="{{ row.id }}">
  <button type="submit">Request approval</button>
</form>
{% endif %}
{% if kids_url %}
<p class="kids"><a href="{{ kids_url }}">Open the Kids Dashboard</a> to see what's blocked and what you've asked
for.</p>
{% endif %}
</body></html>
"""

# Why the page's button didn't send a request, by the ?ask= it was sent
# back with; only these texts are ever shown.
BLOCKED_ASK_LIMIT = "limit"
BLOCKED_ASK_REFUSALS = {
    AskLimits.DECLINED: "A parent already said no to this. You can ask again later.",
    BLOCKED_ASK_LIMIT: "You have a lot of requests waiting. Wait for a parent to answer some first.",
}

# How long after a denial the /blocked page will still offer to attach a
# "Request approval" click to it. Generous enough for a slow device/redirect,
# short enough that two different people getting blocked seconds apart on a
# small home network essentially never collide.
BLOCKED_REQUEST_LOOKBACK_SECONDS = 30

# The proxy answers Squid first and writes its denial a moment later, in
# batches (common/access_log_writer.py, 0.25 s), so a device following
# the redirect can arrive before the row exists, and an older denial
# would be offered in its place (seen on the smoke-test VM, internal #209). The
# page lets one batch land before it looks, then waits a little longer
# when it finds nothing.
BLOCKED_ROW_SETTLE_SECONDS = 0.4
BLOCKED_ROW_WAIT_SECONDS = 0.9
BLOCKED_ROW_POLL_SECONDS = 0.1
# Each waiting page holds one of the dashboard's few threads, so only this
# many wait at once; any more look straight away (internal #463: a device asking
# for the page several times a second stalled the admin app).
BLOCKED_PAGE_WAITERS = 2
_BLOCKED_PAGE_WAITS = threading.BoundedSemaphore(BLOCKED_PAGE_WAITERS)


def _denial_to_show(conn, client_ip):
    if not _BLOCKED_PAGE_WAITS.acquire(blocking=False):
        return _recent_denial(conn, client_ip)

    try:
        deadline = time.monotonic() + BLOCKED_ROW_WAIT_SECONDS
        time.sleep(BLOCKED_ROW_SETTLE_SECONDS)

        while True:
            row = _recent_denial(conn, client_ip)

            if row is not None or time.monotonic() >= deadline:
                return row

            time.sleep(BLOCKED_ROW_POLL_SECONDS)
    finally:
        _BLOCKED_PAGE_WAITS.release()


def _recent_denial(conn, client_ip):
    return RecentDenials(conn, client_ip, since=db.iso_secs_ago(BLOCKED_REQUEST_LOOKBACK_SECONDS)).for_block_page()


@app.route("/blocked")
def blocked():
    # Reached two ways: a bump-mode denial (authz_helper.py, always shows a
    # page) or a splice-mode denial when block_page_mode='redirect'. Either
    # way, authz_helper.py/sni_helper.py just wrote the matching access_log
    # row a moment before this page loaded -- correlating by recency instead
    # of by request identity avoids depending on exactly how Squid's
    # deny_info would need to be configured to pass the original URL through
    # the redirect (version-specific behavior not verified against a live
    # Squid instance; see commit notes). Only rows with a user_id are
    # eligible, matching services/report.approve()'s own requirement, and only
    # the requesting device's own rows (internal #71): household-wide, the newest
    # row was usually some other device's DNS block back-filled every 15 s,
    # so the kid's request was lost and the parent was offered an
    # unrelated grant. request.remote_addr is the real client (the front
    # sets X-Forwarded-For, which this app trusts for one hop).
    conn = get_db()
    # The page lives on the kids' origin (internal #209); the admin port leads
    # there, as /watch and /kids do.
    if KidsFront().admin_front_passed_this_request():
        return redirect(HouseholdOrigins.for_household(conn).blocked_page, code=302)
    row = _denial_to_show(conn, request.remote_addr)
    # A recognized device also gets the way to the Kids Dashboard, which
    # knows why and keeps what was asked for (internal #210).
    kids_link = KidsDashboardLink.for_client(conn, request.remote_addr)
    # No button for a denial no approval can fix (internal #266): it only left a
    # request on the Report that the parent could do nothing with.
    can_ask = row is not None and row["reason"] not in UNAPPROVABLE_REASONS
    return render_template_string(
        BLOCKED_BODY, row=row, can_ask=can_ask, kids_url=kids_link.url if kids_link else None,
        refusal=BLOCKED_ASK_REFUSALS.get(request.args.get("ask", "")),
        page_text=block_page_text(conn, row) if row is not None else None,
    ), 403


@app.route("/blocked/request-approval", methods=["POST"])
def request_approval():
    # Deliberately unauthenticated, same as /blocked itself -- whoever got
    # blocked is the one clicking this. Worst case of abuse is dashboard
    # noise (an extra pending-request row an admin has to dismiss), not any
    # data exposure or access grant: it only sets a timestamp on a row
    # that's already denied and already visible on the Report page.
    #
    # A page on another site cannot press the button for a child: the
    # Origin check above every route refuses a POST that names another
    # origin, and kids-tls refuses a connection under any other name.
    log_id = request.form.get("log_id", "")
    conn = get_db()
    # A page left open from before the move (internal #209) posts to the admin
    # port: nothing is written there, the new page has its own button.
    if KidsFront().admin_front_passed_this_request():
        return redirect(HouseholdOrigins.for_household(conn).blocked_page, code=303)
    row = conn.execute(
        "SELECT id, reason, domain, series_id, user_id, device_id FROM access_log "
        "WHERE id = ? AND allowed = 0 AND approval_requested_at IS NULL AND ip_address = ?",
        (log_id, request.remote_addr),
    ).fetchone()
    if row is None or row["reason"] in UNAPPROVABLE_REASONS:
        return redirect(url_for("blocked"))

    # The Kids Dashboard's own limits (internal #463).
    limits = AskLimits.of(conn, row["user_id"], row["device_id"])
    state = limits.state(row["domain"], row["series_id"])
    if state == AskLimits.DECLINED:
        return redirect(url_for("blocked", ask=AskLimits.DECLINED))
    if state == AskLimits.CAN:
        try:
            limits.refuse_over_the_limit()
        except ServiceError:
            return redirect(url_for("blocked", ask=BLOCKED_ASK_LIMIT))
        conn.execute("UPDATE access_log SET approval_requested_at = ? WHERE id = ?", (db.now_iso(), log_id))
        conn.commit()
    return redirect(url_for("blocked"))


def classic_page_moved(**_ids):
    """An old classic-interface page (removed in the internal planning notes): its
    address answers with a redirect to the same page in the admin app, so
    bookmarks, history and an installed app's old start address keep
    working. The target comes from ui_links' fixed route table and
    query-key allowlist, never from the request, so it can't be an open
    redirect. No sign-in check: the redirect reveals nothing, and the
    admin app asks for the sign-in itself. 302, not 301, so a browser never
    caches it for good."""
    if request.path == "/logout":
        # The old "how to log out of Basic auth" page. /app/ opens the
        # Report (with Sign out in the top bar), or the login page.
        return redirect(f"{ui_links.SPA_BASE}/")
    return redirect(ui_links.spa_url_for(request.path, request.args) or f"{ui_links.SPA_BASE}/")


for _rule in (*ui_links.CLASSIC_PAGE_RULES, "/logout"):
    app.add_url_rule(_rule, "classic_page_moved", classic_page_moved, methods=["GET"])


def _current_admin_session():
    """The SPA session for this request's cookie, or None (the internal planning notes)."""
    return admin_sessions.lookup(api_context.conn(), request.cookies.get(admin_sessions.COOKIE_NAME))


# JSON API + SPA host (the internal planning notes). Deps gives the API what only this
# module owns; lambdas read module globals at call time so monkeypatched
# values (tests) are honoured.
app.extensions["optigate"] = api_context.Deps(
    sign_in_limits=_ADMIN_SIGN_IN_LIMITS,
    log_failed_login=_log_failed_admin_login,
    ca_paths=lambda: (CA_CERT_PATH, CA_KEY_PATH),
    current_session=_current_admin_session,
)
app.register_blueprint(webapi.create_api_blueprint())
api_errors.install_app_handlers(app)
spa_host.register(app)
watch_page.register(app)
kids_page.register(app)
managed_api.register(app)

db.init_db()  # once per process, not per request -- see get_db()'s own comment above
bootstrap_admin()
# No app.secret_key: nothing uses Flask's signed session (sign-in has its
# own sessions table since 20c), so none is made (internal #463).


def _check_stored_secrets_at_startup() -> None:
    """Once per dashboard start, never blocking it: encrypts stored secrets
    still in plain text and says when a first-run password is still in the
    environment (internal #176)."""
    try:
        conn = db.get_conn()
        try:
            startup_secrets = StartupSecrets(conn)
            startup_secrets.encrypt()
            left = startup_secrets.leftover_first_run_passwords(os.environ)
            if left:
                message = (
                    f"{' and '.join(left)} still set in .env, where nothing reads "
                    f"{'it' if len(left) == 1 else 'them'} after the first start. Run ./setup.sh again, or blank "
                    f"{'it' if len(left) == 1 else 'them'} in .env and run 'docker compose up -d', so no copy of "
                    "the password stays on disk or in the container's environment."
                )
                log.warning("%s", message)
                # Once a day at most: this runs at every start.
                if not conn.execute(
                    "SELECT 1 FROM system_events WHERE source = 'first_run_passwords' AND ts >= ? LIMIT 1",
                    (db.iso_secs_ago(86400),),
                ).fetchone():
                    system_events.log_event(conn, "first_run_passwords", "info", message)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 -- best effort, see docstring
        log.exception("start-up stored-secrets check failed")


def _clean_ca_certificate_at_startup() -> None:
    """Once per dashboard start, never blocking it: takes a private key out of the certificate file an
    earlier version stored whole, and says so on Events (internal #819)."""
    try:
        conn = db.get_conn()
        try:
            CaStore(CaPaths(CA_CERT_PATH, CA_KEY_PATH)).take_out_private_key(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 -- best effort, /ca-cert is clean either way
        log.exception("start-up CA certificate check failed")


# The pages' and APIs' own threads; the phones' held connections
# (services/phone_wake.py) get theirs on top.
DASHBOARD_THREADS = 8

# Open connections, most of them idle. Waitress takes no more at its limit, 100 by default, which three
# addresses could fill at the 40 the fronts let each have (dashboard-tls/*.cfg, internal #819).
CONNECTION_LIMIT = 500


def _waitress_options(host: str, port: int) -> dict:
    """In Docker the dashboard listens on 127.0.0.1:8788 behind
    dashboard-tls (HAProxy), which owns the LAN-facing port 8787 and serves
    it over HTTPS -- see dashboard-tls/haproxy.cfg. Trusting its
    X-Forwarded-For/-Proto from 127.0.0.1 keeps request.remote_addr the
    real client (the admin-login rate limiter keys on it) and makes
    request.scheme https. Only one hop is trusted, and HAProxy replaces
    any client-sent X-Forwarded-For, so a client can't pick its own
    address. With network_mode: host another process on the box could
    also connect to 127.0.0.1:8788 and set these headers -- local code on
    the box is already trusted with far more than that."""
    return {
        "host": host,
        "port": port,
        "threads": DASHBOARD_THREADS + PhoneWake.MAX_WAITING,
        "connection_limit": CONNECTION_LIMIT,
        # select() fails on a file number over 1023. Windows, where only the tests run, has no poll().
        "asyncore_use_poll": hasattr(select, "poll"),
        "trusted_proxy": "127.0.0.1",
        "trusted_proxy_count": 1,
        "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"},
        "clear_untrusted_proxy_headers": True,
        # Waitress stores a whole body before Flask sees it, by default up to 1 GiB (internal #463).
        "max_request_body_size": UPLOAD_LIMIT_BYTES,
    }


def main() -> None:
    # Ensures INFO-level log.info()/log.warning() calls in this file
    # AND in captive_portal_server.py/block_page_server.py actually
    # reach `docker compose logs dashboard` -- without this, only
    # WARNING+ surfaced via Python's own bare last-resort handler. In
    # main() (not at module import time) so importing this module for
    # tests never installs a handler on the root logger.
    logging.basicConfig(level=logging.INFO)

    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    port = int(os.environ.get("DASHBOARD_PORT", "8787"))
    from waitress import serve

    # Only started when DASHBOARD_URL is actually set -- same gating
    # condition proxy/entrypoint.sh already uses for Squid's own
    # deny_info line, and for the same reason: with nothing configured
    # to point traffic here, this would just be an idle listener. See
    # block_page_server.py's own module docstring for why this is a
    # separate tiny server on port 80, not a Flask route. Port 443 belongs
    # to kids-tls, which reaches the landing page on the loopback port
    # started here (internal #174).
    if os.environ.get("DASHBOARD_URL"):
        import block_page_server

        # A port already in use must not stop the dashboard itself (internal #463).
        try:
            block_page_server.start(host="0.0.0.0", port=80)
            print("block page server listening on http://0.0.0.0:80", file=sys.stderr, flush=True)
        except OSError as exc:
            log.warning("block page server not started: %s", exc)

        try:
            block_page_server.start_behind_front()
            print(
                f"landing page server listening on http://127.0.0.1:{block_page_server.LANDING_FRONT_PORT}",
                file=sys.stderr, flush=True,
            )
        except OSError as exc:
            log.warning("landing page server for kids-tls not started: %s", exc)

    _check_stored_secrets_at_startup()
    _clean_ca_certificate_at_startup()

    # The OptiGate DNS App's events (/config/dns/events) -> Report rows and
    # device bindings, plus the Report's retention pruning (internal #104). See
    # dns_report_sync.py's docstring.
    import dns_report_sync

    dns_report_sync.DnsReportLoop().start()
    print("dns report sync started", file=sys.stderr, flush=True)

    # The captive-portal login server nftables' own baseline rules
    # redirect unauthenticated_v4's plain-HTTP traffic to (see
    # captive_portal_server.py's own module docstring for the full
    # design). Unlike block_page_server above, this isn't gated behind
    # DASHBOARD_URL -- it's part of the interception feature itself, not
    # an optional cosmetic enhancement -- but CAPTIVE_PORTAL_DISABLED
    # gives an operator a fast, no-redeploy kill switch if something
    # about the live rollout needs to be turned off in a hurry.
    if not os.environ.get("CAPTIVE_PORTAL_DISABLED"):
        import captive_portal_server

        try:
            captive_portal_server.start(host="0.0.0.0", port=3131)
            print("captive portal server listening on http://0.0.0.0:3131", file=sys.stderr, flush=True)
        except OSError as exc:
            log.warning("captive portal server not started: %s", exc)

    # Categories page's "Add category from catalog" picker -- unlike
    # dns_report_sync above, this has nothing to do with the block
    # page and must work regardless of whether DASHBOARD_URL is set, so
    # it's unconditional. Deliberately started from dashboard (always
    # running), not controller/main.py's own category_fetch.run_loop()
    # (gated behind the interception profile) -- browsing/adding
    # categories has nothing to do with interception either. See
    # category_catalog_sync.py's own module docstring.
    category_catalog_sync.start()
    print("category catalog sync poller started", file=sys.stderr, flush=True)

    # Records a system event when the host's diagnostic poller stops or
    # comes back (see diagnostic_poller_status.py).
    diagnostic_poller_status.start()
    nic_live_recorder.start()
    host_tuning_status.start()
    device_performance.start()
    ipv6_watch.start()
    schedule_coverage.start()
    print("diagnostic poller watcher started", file=sys.stderr, flush=True)

    # The update notice: GitHub's newest release once a day, and how each
    # upgrade the host's service ran ended (internal #749).
    import update_watch

    update_watch.UpdateWatch().start()
    print("update watch started", file=sys.stderr, flush=True)

    # Alerts on the children's devices (internal #265); idle while they are off.
    alert_sender.start()
    print("alert sender started", file=sys.stderr, flush=True)

    # Deletes safety scanning's alerts and photos when their time is up (internal #534).
    safety_sweep.start()
    print("safety sweep started", file=sys.stderr, flush=True)

    # Hands the safety worker one stored video at a time to transcribe (internal #534 step 4d).
    safety_transcriber.start()
    print("safety transcriber started", file=sys.stderr, flush=True)

    # The HTTPS certificate dashboard-tls serves on port 8787 -- issued
    # here because this process already holds the CA key (see
    # dashboard_tls.py's module docstring).
    dashboard_tls.start(CA_CERT_PATH, CA_KEY_PATH)
    print("dashboard HTTPS certificate maintainer started", file=sys.stderr, flush=True)

    print(f"dashboard listening on http://{host}:{port}", file=sys.stderr, flush=True)
    serve(app, **_waitress_options(host, port))


if __name__ == "__main__":
    main()
