"""The proxy's check for Amazon's web reader (proxy/authz_helper.py's
_HOST_DECISIONS; design "The table" and "Refusals").

The site is decrypted only for the devices of the people Amazon Kindle is
switched on for (sni_helper); one switched off a moment ago is allowed,
unlogged. For a switched-on person the default is to refuse: paths.py
reads the request and decision.BookPolicy decides it. An opened book and
every refusal are logged, with the book's ID and title in
series_id/series_name and never a query string.
"""
from __future__ import annotations

import integration_registry
from access_log_writer import Decision
from proxy_request import RequestLog
from squid_helper import Field

from og_integrations.kindle.decision import BookPolicy
from og_integrations.kindle.paths import KindleRequest, RequestKind
from og_integrations.kindle.registry import INTEGRATION

KEY = INTEGRATION.key


def _read(hostname: str, method: str, target: str) -> KindleRequest:
    """The request, from the address as Squid wrote it: decoded, it isn't
    what Amazon is sent (capture K35). One to a name under the site's
    host, which is decrypted with it, is never a known one."""
    if not isinstance(target, Field):
        return KindleRequest.unreadable()

    request = KindleRequest.parse(method, target.raw)

    if hostname.lower().rstrip(".") != INTEGRATION.site.host:
        return KindleRequest(RequestKind.UNKNOWN, (), request.path)
    return request


def decide(conn, device, user, hostname, path, referer, client_ip, local_ip, method="-") -> Decision:
    """authz_helper's check; the arguments are every host check's."""
    log = RequestLog.of(device, user, hostname, path, client_ip)

    if not integration_registry.enabled_for_user(conn, KEY, log.user_id):
        return Decision.allow()

    request = _read(hostname, method, path)
    verdict = BookPolicy(conn).decide(log.user_id, request)
    if verdict.reason is None:
        return Decision(verdict.allowed)

    return Decision(verdict.allowed, (log.at(request.path).entry(verdict.allowed, verdict.reason, verdict.book, verdict.title),))
