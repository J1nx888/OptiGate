#!/usr/bin/env python3
"""Captive-portal login server. nftables redirects PREAUTH
(unauthenticated_v4) devices' plain-HTTP traffic here (see
phase3/nftables-manager's baseline rules) -- no changes are needed on
that side to add or modify what this module does.

Every GET returns the same login page regardless of path or Host
header. This is deliberate: every major OS's captive-portal detector
probes a specific plain-HTTP URL expecting an exact response (Apple:
`captive.apple.com/hotspot-detect.html` -> "Success"; Android/Chrome:
`.../generate_204` -> a bare 204; Windows:
`www.msftconnecttest.com/connecttest.txt` -> "Microsoft Connect Test";
Firefox: `detectportal.firefox.com/success.txt` -> "success"). Any
other response is what makes each OS show its "Sign in to network" UI,
which then opens exactly the URL it just probed -- since nftables
redirects by source IP and port, not hostname, that request lands back
here regardless of which URL it was, so one handler covers every OS
without per-OS branching.

Nothing here needs to detect or announce a successful login: once
`is_authenticated` flips, controller/main.py's own reconcile loop
moves the device from `unauthenticated_v4` to `authenticated_v4` (see
controller/policy_state.py) within one poll interval. From that point
the device's port-80 traffic isn't redirected here at all, so the OS's
own next re-probe reaches the real detection endpoint directly and
dismisses its UI on its own.

No interception for HTTPS (tcp/443) -- deliberate, not an oversight:
there is no cert this project's own CA can present that an ungated
device already trusts (same reasoning as block_page_server.py's own
choice never to terminate TLS for a domain a device hasn't been told
to trust). A user who notices the redirect and never completes a
plain-HTTP request could evade the prompt indefinitely; tracked as a
possible future hardening item in the internal development log rather than added here
without checking it doesn't also break the OS's own captive-portal
webview, which sometimes needs its own HTTPS requests to render.

There is no admin action on this page any more (internal #43): it used to
take the dashboard admin password over plain HTTP, readable by anyone
who could see the LAN traffic. Instead the page shows the device's IP
and MAC address, so a parent can find it in the dashboard's HTTPS
"New on the network" card and say whose it is there.

The kid login requires a device name before it succeeds, unless the
device already has one -- see `_render()`'s and `_handle_login()`'s own
`needs_label` checks.
"""
from __future__ import annotations

import html
import logging
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import auth
import db
import rate_limit
import system_events
from device_identity import resolve_device

log = logging.getLogger("dashboard.captive_portal_server")

# Rate-limits the login form below against brute-force guessing -- a
# kid's own password is realistically short/weak, and this form has no
# other protection.
_MAX_ATTEMPTS = 5
_WINDOW_SECONDS = 60.0
_LOGIN_LIMITER = rate_limit.RateLimiter(_MAX_ATTEMPTS, _WINDOW_SECONDS)

# Per account, across every source IP (internal #79): a LAN device can pick any
# IP (aliases, randomized MACs getting new leases), so the per-IP limit
# alone allowed effectively unlimited guessing at one kid's password.
# Keyed by lowercased username.
_ACCOUNT_MAX_ATTEMPTS = 10
_ACCOUNT_WINDOW_SECONDS = 300.0
_ACCOUNT_LIMITER = rate_limit.RateLimiter(_ACCOUNT_MAX_ATTEMPTS, _ACCOUNT_WINDOW_SECONDS)

# A password check takes a core for a fifth of a second or more, and this
# server has a thread for every connection (internal #823). The rest wait their turn.
_PASSWORD_CHECKS_AT_ONCE = 2
_PASSWORD_CHECKS = threading.BoundedSemaphore(_PASSWORD_CHECKS_AT_ONCE)

# Verified against when the username doesn't exist, so a wrong username
# costs the same PBKDF2 time as a wrong password and response timing
# doesn't reveal which usernames exist (internal #79).
_DUMMY_PASSWORD_HASH = auth.hash_password("not-a-real-password")

# Caps how much of an attacker-controlled username this module will ever
# write into system_events.message -- that column has no length limit of
# its own, and this is a field a hostile client fully controls on every
# single failed attempt.
_LOGGED_USERNAME_MAX_LEN = 100


def _log_failed_login(
    conn: sqlite3.Connection, source: str, client_ip: str, username: str, mac_address: str | None = None
) -> None:
    """Writes a dashboard-visible Events-page row for a failed login
    attempt, alongside (not instead of) the log.info/
    log.warning calls at each call site below. Never logs the attempted
    password, only the username and source IP.

    `mac_address` is stored in `detail`, not a new column: it lets
    dashboard.py's pending-devices card answer "has this specific
    device already tried and been denied" via a plain `detail = ?`
    lookup."""
    truncated = username[:_LOGGED_USERNAME_MAX_LEN]
    system_events.log_event(
        conn, source, "error",
        f"Failed login attempt from {client_ip} (username: {truncated!r})",
        detail=mac_address,
    )

_PAGE_TEMPLATE = """\
<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Sign in</title>
<style>
:root{{color-scheme:light dark;}}
body{{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:24rem;margin:4rem auto;
padding:0 1.25rem;text-align:center;color:#1e293b;}}
@media (prefers-color-scheme:dark){{body{{color:#e5eaf3;}}}}
.icon{{width:56px;height:56px;border-radius:16px;background:#2f6fed;display:inline-flex;
align-items:center;justify-content:center;margin:0 auto 1rem;}}
h1{{font-size:1.15rem;margin:0 0 .5rem;}}
p{{font-size:.92rem;opacity:.75;}}
.error{{color:#dc2626;font-size:.85rem;margin:0 0 .75rem;}}
form{{display:flex;flex-direction:column;gap:.6rem;margin-top:1.25rem;}}
input,select{{font-size:1rem;padding:.55rem .7rem;border-radius:8px;border:1px solid #94a3b8;
background:transparent;color:inherit;}}
button{{font-size:1rem;padding:.6rem;border-radius:8px;border:none;background:#2f6fed;
color:white;cursor:pointer;}}
.device{{margin-top:1.75rem;text-align:left;font-size:.85rem;border:1px solid #94a3b8;
border-radius:8px;padding:.6rem .8rem;}}
.device p{{margin:.2rem 0;}}
.device code{{font-size:.9rem;}}
</style></head><body>
<div class='icon'>
<svg width='28' height='28' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2.2'
stroke-linecap='round' stroke-linejoin='round'><path d='M12 3l8 3.5v5.2c0 4.7-3.2 8.6-8 9.8
-4.8-1.2-8-5.1-8-9.8V6.5L12 3z'/></svg>
</div>
<h1>Sign in to use the internet</h1>
<p>This device hasn't logged in yet. Use your own username and password below.</p>
{error}
<form method="post" action="/">
  <input type="text" name="username" placeholder="Username" autocapitalize="none" autocorrect="off" required>
  <input type="password" name="password" placeholder="Password" required>
{label_field}
  <button type="submit">Sign in</button>
</form>
<div class="device">
<p><strong>Parent?</strong> Let this device online, leave it unfiltered, or put it in a group from the
dashboard under <em>Devices &gt; New on the network</em>. It's this device:</p>
{device_info}
</div>
</body></html>
"""

# Rendered in both forms above via the same {label_field} placeholder,
# only when the device this request resolves to doesn't already have a
# label -- see _render()'s own `needs_label` param.
_LABEL_FIELD_TEMPLATE = """\
  <input type="text" name="label" placeholder="Name this device (e.g. Alex's phone)" value="{value}" required>\
"""


_SUCCESS_TEMPLATE = """\
<!doctype html><html><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>Signed in</title>
<style>
:root{{color-scheme:light dark;}}
body{{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:24rem;margin:4rem auto;
padding:0 1.25rem;text-align:center;color:#1e293b;}}
@media (prefers-color-scheme:dark){{body{{color:#e5eaf3;}}}}
h1{{font-size:1.15rem;margin:0 0 .5rem;}}
p{{font-size:.92rem;opacity:.75;}}
.note{{background:#fef3c7;color:#92400e;border-radius:8px;padding:.6rem .8rem;
text-align:left;margin-top:1.25rem;}}
@media (prefers-color-scheme:dark){{.note{{background:#3f2d0a;color:#fcd34d;}}}}
</style></head><body>
<h1>You're signed in.</h1>
<p>It can take up to about 10 seconds for this device's internet access to
actually open up. Try reloading whatever page you were on.</p>
{bump_reminder}
</body></html>
"""

# Shown on the success page only when this same user already has a
# DIFFERENT device with SSL-Bump enabled -- this login only ever grants
# DNS-tier access, so a kid used to full access on another device would
# otherwise have no idea why this one is more limited.
_BUMP_REMINDER_HTML = (
    '<p class="note">Heads up: this is only basic (DNS-level) access. '
    "Your other device has extra access set up by a parent -- ask them "
    "to do the same for this one if you need it here too.</p>"
)



def _device_info_html(client_ip: str, mac_address: str | None) -> str:
    mac_html = (
        f"<code>{html.escape(mac_address)}</code>" if mac_address else "not identified yet -- reload in a few seconds"
    )
    return (
        f"<p>IP address: <code>{html.escape(client_ip)}</code></p>\n"
        f"<p>MAC address: {mac_html}</p>"
    )


def _render(
    username_error: str | None = None,
    *, needs_label: bool = False, label_value: str = "", client_ip: str = "", mac_address: str | None = None,
) -> bytes:
    error_html = f'<p class="error">{html.escape(username_error)}</p>' if username_error else ""
    # label_value re-populates what was already typed across a
    # validation error (a wrong password, a paused account)
    # so a multi-field mistake doesn't cost retyping the device's name.
    label_field = _LABEL_FIELD_TEMPLATE.format(value=html.escape(label_value)) if needs_label else ""
    return _PAGE_TEMPLATE.format(
        error=error_html, label_field=label_field, device_info=_device_info_html(client_ip, mac_address),
    ).encode("utf-8")


def _render_success(show_bump_reminder: bool) -> bytes:
    reminder_html = _BUMP_REMINDER_HTML if show_bump_reminder else ""
    return _SUCCESS_TEMPLATE.format(bump_reminder=reminder_html).encode("utf-8")


# The login form is a few short fields; anything bigger is not a real
# submission (internal #80).
_MAX_BODY_BYTES = 16 * 1024



class _CaptivePortalHandler(BaseHTTPRequestHandler):
    # Any LAN device can reach this unauthenticated server. Without a
    # timeout an idle connection held its thread forever, so enough of
    # them exhausted the whole dashboard process (internal #80).
    timeout = 15
    # BaseHTTPRequestHandler logs every request to stderr via
    # log_message() by default -- redirect through the logging module,
    # matching block_page_server.py's own precedent.
    def log_message(self, format: str, *args) -> None:  # noqa: A002 -- matches stdlib's own signature
        log.info("%s - %s", self.address_string(), format % args)

    def _send_html(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        # Every response here is per-device, per-moment login state --
        # never something an OS's own captive-portal prober or a
        # browser should cache and reuse.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 -- BaseHTTPRequestHandler's own naming convention
        # Same response regardless of path/Host -- see the module
        # docstring. Resolving the device decides up front whether the
        # form needs to ask for a name (see _render()'s own
        # `needs_label`) -- a device that can't be resolved yet simply
        # isn't asked.
        conn = db.get_conn()
        try:
            device = resolve_device(conn, self.client_address[0])
            needs_label = device is not None and not (device["label"] or "").strip()
            page = self._page(conn, needs_label=needs_label)
        finally:
            conn.close()
        self._send_html(200, page)

    def _page(
        self, conn: sqlite3.Connection, error: str | None = None, *, needs_label: bool = False, label_value: str = ""
    ) -> bytes:
        """The login page for this client, with its IP and MAC shown so a
        parent can find it in the dashboard."""
        client_ip = self.client_address[0]
        device = resolve_device(conn, client_ip)
        return _render(
            error, needs_label=needs_label, label_value=label_value,
            client_ip=client_ip, mac_address=device["mac_address"] if device else None,
        )

    def do_HEAD(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        # Bounded: a negative Content-Length meant "read until the client
        # closes" and a huge one was read in full, either of which let any
        # LAN device exhaust the dashboard process's memory (internal #80).
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = -1
        if length < 0 or length > _MAX_BODY_BYTES:
            self.send_error(413 if length > _MAX_BODY_BYTES else 400)
            return
        raw_body = self.rfile.read(length) if length else b""
        fields = parse_qs(raw_body.decode("utf-8", errors="replace"))
        path = self.path.split("?", 1)[0]

        conn = db.get_conn()
        try:
            # Every path is the kid-login form, matching do_GET's own
            # "same response regardless of path" design. The old /admin
            # action is gone (internal #43); a POST there is just a login
            # attempt with no username.
            username = (fields.get("username") or [""])[0].strip()
            password = (fields.get("password") or [""])[0]
            label = (fields.get("label") or [""])[0].strip()
            self._handle_login(conn, username, password, label)
        finally:
            conn.close()

    def _refuse_limited(self, conn: sqlite3.Connection, client_ip: str, username: str) -> None:
        log.warning("rate-limited login attempt from %s for %r", client_ip, username)
        self._send_html(200, self._page(conn, "Too many attempts -- wait a minute before trying again."))

    def _handle_login(self, conn: sqlite3.Connection, username: str, password: str, label: str) -> None:
        client_ip = self.client_address[0]
        if _LOGIN_LIMITER.is_limited(client_ip) or _ACCOUNT_LIMITER.is_limited(username.lower()):
            self._refuse_limited(conn, client_ip, username)
            return

        device = resolve_device(conn, client_ip)
        if device is None:
            # Reaching here requires an active device_bindings row (how
            # this request got redirected here at all), so None means it
            # was deactivated in the narrow window since. Fails closed
            # with an honest explanation rather than retrying silently.
            log.warning("login attempt from %s but no active binding was found", client_ip)
            self._send_html(
                200,
                self._page(
                    conn, "We couldn't identify your device on the network yet -- try again shortly.",
                ),
            )
            return

        # Computed once, up front, so a device that already has a name
        # (from an earlier login, or set on the Devices page) is never
        # asked again.
        needs_label = not (device["label"] or "").strip()

        if not username or not password:
            # A real login never has an empty username or password (both
            # fields are `required`) -- this is an OS captive-portal
            # assistant auto-POSTing the bare form, or a resubmitted blank
            # one. Re-render and stop: this can never succeed, so it's
            # not worth logging or spending the rate-limit budget on.
            self._send_html(200, self._page(conn, needs_label=needs_label, label_value=label))
            return

        # Case-insensitive on purpose -- nothing else about this login
        # (the password, the admin dashboard login) is case-sensitive.
        # add_user() refuses a second username differing only by case,
        # so this can never become ambiguous.
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()

        # Counted before the check, so guesses sent at the same moment can't all get through (internal #823).
        # Only real accounts are counted: made-up names would each hold memory (internal #463).
        if not _LOGIN_LIMITER.try_acquire(client_ip):
            self._refuse_limited(conn, client_ip, username)
            return
        if user is not None and not _ACCOUNT_LIMITER.try_acquire(username.lower()):
            _LOGIN_LIMITER.release(client_ip)
            self._refuse_limited(conn, client_ip, username)
            return

        with _PASSWORD_CHECKS:
            password_ok = auth.verify_password(password, user["password_hash"] if user else _DUMMY_PASSWORD_HASH)
        if user is None or not password_ok:
            log.info("failed login for username=%r from device %s", username, device["mac_address"])
            _log_failed_login(conn, "captive_portal_login", client_ip, username, mac_address=device["mac_address"])
            self._send_html(
                200,
                self._page(
                    conn, "Incorrect username or password.",
                    needs_label=needs_label, label_value=label,
                ),
            )
            return

        # Only this attempt is given back, never the wrong ones before it: one
        # kid's success must not hand a fresh attempts budget to a guess at
        # another account from the same device.
        _LOGIN_LIMITER.release(client_ip)
        _ACCOUNT_LIMITER.release(username.lower())

        if needs_label and not label:
            # Credentials are correct -- only the missing name blocks
            # this login. Not a credential guess (don't touch the rate
            # limiter) and not a failure worth logging, same as the
            # blank-submission branch above.
            self._send_html(
                200,
                self._page(
                    conn, "Please also give this device a name (e.g. \"Alex's phone\") so it's easy to find later.",
                    needs_label=True, label_value=label,
                ),
            )
            return

        if user["paused_at"] or db.household_paused(conn):
            # Correct credentials, but this kid (or the whole house) is
            # paused. Logging the device in would hand a paused kid a
            # working new device (internal #42); the policy overlay would
            # quarantine it anyway, so say so instead of "success".
            self._send_html(
                200,
                self._page(
                    conn, "Internet is paused for this account right now. Ask a parent to resume it.",
                    needs_label=needs_label, label_value=label,
                ),
            )
            return

        # Grants DNS-tier access ONLY -- never bump_enabled. Both
        # COALESCEs are no-ops when already set: user_id so a device an
        # admin already assigned to a user/group keeps that assignment,
        # label so an already-named device keeps its name (`label` is
        # only ever non-empty here when needs_label was True, and the
        # check above already rejected an empty one in that case).
        conn.execute(
            # user_id only for a device with no group (a device can't have
            # both -- the CHECK constraint made this raise and drop the
            # connection) and that isn't ignored (internal #121).
            "UPDATE devices SET is_authenticated = 1, needs_owner = 0, "
            "user_id = CASE WHEN group_id IS NULL AND ignored = 0 THEN COALESCE(user_id, ?) ELSE user_id END, "
            "label = COALESCE(label, ?) WHERE id = ?",
            (user["id"], label or None, device["id"]),
        )
        conn.commit()
        log.info("device %s authenticated as %s", device["mac_address"], username)
        # Auditable, dashboard-visible record that a device joined via
        # the portal -- the counterpart to the failed-attempt rows above.
        system_events.log_event(
            conn, "captive_portal_login", "info",
            f"{username!r} logged in from device {device['mac_address']} ({client_ip})",
        )

        # Does this same user already have a DIFFERENT device with
        # SSL-Bump enabled? If so, this login -- DNS-tier only, always
        # -- is a real step down from what they're used to elsewhere,
        # worth explaining rather than leaving them to wonder why
        # something that works on their other device doesn't work here.
        has_bump_elsewhere = conn.execute(
            "SELECT 1 FROM devices WHERE user_id = ? AND bump_enabled = 1 AND id != ? LIMIT 1",
            (user["id"], device["id"]),
        ).fetchone() is not None
        self._send_html(200, _render_success(has_bump_elsewhere))



def start(host: str = "0.0.0.0", port: int = 3131) -> ThreadingHTTPServer:
    """Starts the captive-portal server on its own background thread
    and returns the live server object -- call `.shutdown()` on it to
    stop. `ThreadingHTTPServer` (not the single-threaded `HTTPServer`,
    same reasoning as block_page_server.py) so one slow/hanging client
    can't block every other gated device's login attempt, and so each
    request handler runs on its own thread -- required here (unlike
    block_page_server.py) since do_POST opens its own sqlite3
    connection per request; sqlite3.Connection objects are only usable
    from the thread that created them.
    """
    server = ThreadingHTTPServer((host, port), _CaptivePortalHandler)
    thread = threading.Thread(target=server.serve_forever, name="captive-portal-server", daemon=True)
    thread.start()
    return server
