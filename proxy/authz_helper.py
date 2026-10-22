#!/usr/bin/env python3
"""Squid `external_acl_type` helper for the HTTP-layer decision on every
request that reaches it -- primarily bump-mode domains (the ones
ssl_bump fully decrypts, per sni_helper.py's 'bump' check), but ALSO
every plain-HTTP request from a bump_v4 device, regardless of that
domain's own mode, since plain HTTP has no SNI/TLS stage for
sni_helper.py's own trusted/bump/splice checks to run against first.

Protocol (format `%>a %DST %PATH %>la %>lp %{Referer}>h %DATA`): one line
per request, seven percent-encoded fields, respond "OK" or "ERR".
`%>la`/`%>lp` are the address and port the device actually connected to
(intercept mode recovers them from the kernel), used by the plain-HTTP
destination check below. `%{Referer}>h` is the request's Referer ("-"
when absent), used only by the YouTube Curated check below. The trailing
%DATA field is
always "-" and otherwise unused -- it must still be declared and
consumed, because Squid always appends %DATA to an external_acl_type FORMAT
that doesn't already include it (see squid.conf.template's comment).

Identity is resolved from `%>a` (the client's source IP) via
common/device_identity.py's device_bindings-based lookup, same as
sni_helper.py.

A plain-HTTP request (any port but 443) must first really be going to
the site its Host header names -- see common/destination_check.py (GH
#68). Otherwise a hosts-file entry or a hand-made request could name an
allowed site while connecting to another one, and get the allowed
site's verdict. A mismatch is denied as `address_mismatch`; when no
resolver answers, `address_unverified` (fails closed).

For a plain-HTTP request, an unconfigured or 'trusted' domain is allowed
outright and a 'splice' domain gets the same per-user/group/device check
as sni_helper.py's handle_splice() -- mirroring what would happen over
HTTPS, since plain HTTP never reaches sni_helper.py's own checks. Only
'bump'-mode domains go through the full decision order below:
  1. Client's IP must resolve to a known device (any device -- a bare
     device_bindings match, not a user), and be inside the configured LAN.
  2. Domain must be globally allowed, or assigned to this device's user,
     its group, or the device itself directly -- see
     common/matching.py's device_domain_reason().
  2b. If it's YouTube's embedded-player host (www.youtube-nocookie.com):
     the YouTube Curated check, _decide_youtube() -- see its docstring.
     Routed by hostname, not domains.kind (plan decision P1).
  3. If it's the Crunchyroll domain: resolve watch/playback requests to
     their parent show via the CMS API (cached) and check the user's show
     list -- only WATCH_PAGE/PLAYBACK (actually watching) are gated this
     way. Browsing/discovery (a show's own page, its episode lists, the
     "up next" recommendation feed, and other CMS metadata) is always
     allowed, per the owner's 2026-09-19 policy: a kid can browse and
     discover any show and ask for approval, without needing to already
     be approved just to look -- see cr_urls.py's own RequestKind
     docstrings for which shapes fall in which bucket. Gated requests
     require a resolved user -- user_shows has no group/device
     equivalent, see decide()'s own "show_requires_user" case.
  4. Otherwise: the request's path must match one of the domain's
     configured allowed-paths. A domain with no path rules allows ONLY
     the bare root ("/") -- see `_path_allowed_or_bare_root()` -- so bump
     mode is deny-by-default beyond the homepage until an admin adds
     path rules for whatever else should be reachable. A domain with at
     least one path rule is unaffected -- only its own rules matter.

Every decision is logged (deduped): decide() returns a Decision
(common/access_log_writer.py), the verdict plus its log rows. Squid is
answered first; the rows are written afterwards, off this path (internal #166).
"""
from __future__ import annotations

import sys

sys.path.insert(0, "/opt/optigate")

import cr_urls
import destination_check
import device_identity
import integration_registry
import matching
import series_resolve
import squid_helper
import yt_api
import yt_policy
import yt_urls
from access_log_writer import AccessLogEntry, Decision


def _split_host_port(dst: str) -> str:
    if dst.startswith("["):  # IPv6 literal, rare on a home LAN but be safe
        return dst.split("]")[0].lstrip("[")
    return dst.split(":", 1)[0]


def _series_name(conn, series_id: str | None) -> str | None:
    """Best-effort human title for a Crunchyroll series id, stored on the
    access_log row so the Report page can show the name next to the id.
    Cheap, indexed, no network: if ANY user has this show approved,
    `user_shows.series_name` already holds its title. A blocked show
    nobody has approved returns None here -- the Report page resolves
    and back-fills that case via cr_api at render time, off the request
    path."""
    if not series_id:
        return None
    row = conn.execute(
        "SELECT series_name FROM user_shows WHERE series_id = ? AND series_name <> '' LIMIT 1",
        (series_id,),
    ).fetchone()
    return row["series_name"] if row else None


def decide(conn, client_ip: str, dst: str, path: str, local_ip: str = "-", local_port: str = "-",
           referer: str = "-", _data: str = "-") -> Decision:
    hostname = _split_host_port(dst)
    path = path or "/"

    # Network-tier check first: a request whose source IP is not on the
    # configured LAN is refused regardless of whether it maps to a known
    # device. Deliberately before identity resolution: since
    # common/identity.record_binding() rejects off-LAN IPs at discovery
    # time, an off-LAN client has no device_bindings row to resolve, but
    # must still be denied and logged as `outside_lan` -- so this check
    # can't depend on a resolved identity.
    if not matching.ip_in_configured_lan(conn, client_ip):
        lan_uid, lan_uname, lan_did = device_identity.log_identity_fields(None, None)
        return Decision(False, (AccessLogEntry(
            user_id=lan_uid, username=lan_uname, domain=hostname,
            path=path, allowed=False, reason="outside_lan", device_id=lan_did, ip_address=client_ip,
        ),))

    # Resolve the DEVICE first, not the user -- a group- or device-only
    # assignment has no `users` row at all, but is still a real identity
    # (see common/matching.py's device_domain_reason()). A source IP
    # with no active device_bindings row (never seen, or stale) is
    # denied, unlogged.
    device = device_identity.resolve_device(conn, client_ip)
    if device is None:
        return Decision.deny()

    user = device_identity.resolve_user_for_device(conn, device)
    user_id, username, device_id = device_identity.log_identity_fields(device, user)

    # Plain HTTP only: over HTTPS, Squid checks the server's certificate
    # against the name instead. "-" means Squid didn't say (not sent).
    if local_ip != "-" and local_port not in ("443", "-"):
        verdict = destination_check.check(hostname, local_ip)
        if verdict != destination_check.OK:
            reason = "address_mismatch" if verdict == destination_check.MISMATCH else "address_unverified"
            return Decision(False, (AccessLogEntry(
                user_id=user_id, username=username, domain=hostname,
                path=path, allowed=False, reason=reason, device_id=device_id, ip_address=client_ip,
            ),))

    domain = matching.find_domain(conn, hostname)

    if domain is None:
        # Unconfigured domains are default-allow at the DNS tier -- this
        # plain-HTTP path must not re-deny one just because it isn't
        # mode='bump'.
        return Decision(True, (AccessLogEntry(
            user_id=user_id, username=username, domain=hostname,
            path=path, allowed=True, reason="unconfigured_domain", device_id=device_id, ip_address=client_ip,
        ),))

    if domain["mode"] == "trusted":
        # Matches sni_helper.py's handle_trusted()/"trusted mode is
        # deliberately never logged" convention -- always spliced,
        # unchecked, at every layer this project has.
        return Decision.allow()

    if domain["mode"] == "splice":
        # Matches sni_helper.py's handle_splice() exactly -- this is
        # the plain-HTTP version of the same per-user/group/device
        # authorization check, no path/show-level refinement (that's
        # bump-mode-only, below).
        reason = matching.device_domain_reason(conn, device, domain)
        allowed = reason is not None
        return Decision(allowed, (AccessLogEntry(
            user_id=user_id, username=username, domain=hostname,
            path=path, allowed=allowed, reason=reason or "domain_not_assigned", device_id=device_id, ip_address=client_ip,
        ),))

    if domain["mode"] != "bump":
        # Unreachable in practice -- domains.mode's own CHECK constraint
        # only allows 'splice'/'bump'/'trusted', all three handled
        # above. Defensive only.
        return Decision.deny()

    reason = matching.device_domain_reason(conn, device, domain)
    if reason is None:
        return Decision(False, (AccessLogEntry(
            user_id=user_id, username=username, domain=hostname,
            path=path, allowed=False, reason="domain_not_assigned", device_id=device_id, ip_address=client_ip,
        ),))

    if hostname.lower() == yt_policy.EMBED_HOST:
        return _decide_youtube(conn, device, user, hostname, path, referer, client_ip)

    if domain["kind"] == "crunchyroll":
        if user is None:
            # The domain itself is authorized (via group/device), but
            # user_shows is keyed by user_id only -- there's no
            # group/device-level show list to check against. Fails
            # closed rather than either silently allowing every show or
            # crashing on a None user_id below.
            return Decision(False, (AccessLogEntry(
                user_id=user_id, username=username, domain=hostname,
                path=path, allowed=False, reason="show_requires_user", device_id=device_id, ip_address=client_ip,
            ),))
        if not integration_registry.enabled_for_user(conn, integration_registry.CRUNCHYROLL, user["id"]):
            # The integration is not switched on for this person (internal #172):
            # they are not managed by it, so no show check and no path
            # check. The site is still decrypted on this device, because
            # decryption is chosen per domain and device, not per person.
            # Not logged: one row per request of a site nobody is
            # checking would bury the Report.
            return Decision.allow()
        return _decide_crunchyroll(conn, user, hostname, path, domain, client_ip, device_id)

    if not _path_allowed_or_bare_root(conn, domain["id"], path):
        return Decision(False, (AccessLogEntry(
            user_id=user_id, username=username, domain=hostname,
            path=path, allowed=False, reason="path_not_allowed", device_id=device_id, ip_address=client_ip,
        ),))

    return Decision(True, (AccessLogEntry(
        user_id=user_id, username=username, domain=hostname,
        path=path, allowed=True, reason=reason, device_id=device_id, ip_address=client_ip,
    ),))


def _has_any_path_rules(conn, domain_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM domain_paths WHERE domain_id = ? LIMIT 1", (domain_id,)
    ).fetchone()
    return row is not None


def _path_allowed_or_bare_root(conn, domain_id: int, path: str) -> bool:
    """Whether `path` is allowed for `domain_id`'s configured path rules,
    for both the generic bump-domain check above and Crunchyroll's own
    "OTHER request shape" fallback below. A domain with zero configured
    rows in `domain_paths` allows only the bare root ("/"),
    deny-by-default otherwise; a domain with at least one rule delegates
    entirely to `matching.path_allowed()`."""
    if _has_any_path_rules(conn, domain_id):
        return matching.path_allowed(conn, domain_id, path)
    return path == "/"


def _decide_crunchyroll(conn, user, hostname: str, path: str, domain, client_ip: str | None = None,
                        device_id: int | None = None) -> Decision:
    username = user["username"]
    url = f"https://{hostname}{path}"
    request = cr_urls.classify(url)

    if request.kind is cr_urls.RequestKind.CMS_OBJECTS:
        return Decision.allow()  # metadata only, matches v1 behavior

    if request.kind is cr_urls.RequestKind.BLOCKED_SHAPE:
        return Decision(False, (AccessLogEntry(
            user_id=user["id"], username=username, domain=hostname, ip_address=client_ip, device_id=device_id,
            path=path, allowed=False, reason="blocked_shape",
        ),))

    if request.kind is cr_urls.RequestKind.OTHER:
        # Not a recognized watch/playback/series/CMS shape. Falls back
        # to the configured path allowlist for this domain instead of
        # allowing blindly, so an endpoint the classifier doesn't know
        # about isn't automatically open. defaults.py seeds this domain
        # with a real path list, so this fallback shouldn't normally be
        # reached.
        if _path_allowed_or_bare_root(conn, domain["id"], path):
            return Decision.allow()
        return Decision(False, (AccessLogEntry(
            user_id=user["id"], username=username, domain=hostname, ip_address=client_ip, device_id=device_id,
            path=path, allowed=False, reason="path_not_allowed",
        ),))

    if request.kind is cr_urls.RequestKind.SERIES_PAGE or request.kind is cr_urls.RequestKind.UP_NEXT:
        # Browsing/discovery, not watching -- owner policy from
        # 2026-09-19: a show's own page (its title/description/episode
        # grid) and the "up next" recommendation feed are both
        # metadata, the same way CMS_OBJECTS/CMS_SERIES already are, so
        # a kid can browse and discover anything and ask for approval,
        # without needing to already be approved just to LOOK. Only
        # WATCH_PAGE/PLAYBACK below -- actually watching -- require
        # show approval. Unconditionally allowed and unlogged, matching
        # CMS_OBJECTS' own "metadata only, matches v1 behavior"
        # treatment -- the real "ask me to approve this" moment still
        # surfaces correctly via a genuine WATCH_PAGE/PLAYBACK denial
        # when a kid actually tries to watch something unapproved.
        return Decision.allow()

    # WATCH_PAGE / PLAYBACK: resolve object/episode IDs to their parent series first.
    resolved = series_resolve.resolve_series_ids(conn, request.ids)
    if resolved is None:
        return Decision(False, (AccessLogEntry(
            user_id=user["id"], username=username, domain=hostname, ip_address=client_ip, device_id=device_id,
            path=path, allowed=False, reason="resolution_failed",
        ),))

    entries = []
    for object_id in request.ids:
        series_id = resolved.get(object_id)
        show_ok = series_id is not None and matching.user_has_show(conn, user["id"], series_id)
        entries.append(AccessLogEntry(
            user_id=user["id"], username=username, domain=hostname, ip_address=client_ip, device_id=device_id,
            path=path, allowed=show_ok,
            reason="show_approved" if show_ok else "show_not_approved",
            series_id=series_id, series_name=_series_name(conn, series_id),
        ))

    return Decision(all(entry.allowed for entry in entries), tuple(entries))


def _decide_youtube(conn, device, user, hostname: str, path: str, referer: str, client_ip: str) -> Decision:
    """YouTube's embedded-player host, decrypted only for the Curated stage
    (the internal design notes, common/yt_policy.py).

    By whether the integration is on for this device's person
    (yt_policy.effective_stage(), which is None while the household switch
    is off):
      - not switched on: allowed, unlogged -- ordinary embedded videos on
        other websites keep working on a bump device;
      - switched on (curated): by request class (common/yt_urls.py):
          STATIC, PLAYER_API -> allowed, unlogged (the player's own code,
              pings and API; PLAYER_API carries ids only in its POST body,
              which phase 2's ICAP check would cover);
          STATS -> always allowed (blocking stats doesn't stop playback),
              but any unapproved id is logged yt_unapproved_play -- the
              server-side "what is actually playing" detection;
          EMBED_PAGE -> the Referer must be a Watch-page origin
              (yt_bad_referer otherwise), then yt_policy.decide_video(),
              which may look an uncached video up (1 quota unit);
          EMBED_OTHER, OTHER -> denied, yt_blocked_shape.

    Rows carry the video id and title in series_id/series_name (plan
    decision P7), so the Report shows which video it was."""
    user_id, username, device_id = device_identity.log_identity_fields(device, user)

    def row(allowed: bool, reason: str, video_id: str | None = None, title: str | None = None) -> AccessLogEntry:
        return AccessLogEntry(
            user_id=user_id, username=username, domain=hostname, path=path,
            allowed=allowed, reason=reason, device_id=device_id, ip_address=client_ip,
            series_id=video_id, series_name=title,
        )

    if yt_policy.effective_stage(conn, device) != yt_policy.STAGE_CURATED:
        return Decision.allow()

    request = yt_urls.classify(path)
    kind = request.kind
    if kind in (yt_urls.YtRequestKind.STATIC, yt_urls.YtRequestKind.PLAYER_API):
        return Decision.allow()
    if kind is yt_urls.YtRequestKind.STATS:
        unapproved = []
        for video_id in request.video_ids:
            video = yt_policy.decide_video(conn, device, video_id)  # cache only: never spend quota here
            if not video.allowed:
                unapproved.append(row(True, "yt_unapproved_play", video_id, video.title))
        return Decision.allow(*unapproved)
    if kind is yt_urls.YtRequestKind.EMBED_PAGE:
        video_id = request.video_ids[0]
        if yt_policy.referer_origin(referer) not in yt_policy.watch_origins(conn):
            # What the browser sent instead, origin only, so a refusal of
            # an approved video can be explained later (internal #266).
            print(
                f"authz yt_bad_referer: device={device_id} video={video_id} "
                f"referer={yt_policy.describe_referer(referer)}",
                file=sys.stderr, flush=True,
            )
            return Decision.deny(row(False, "yt_bad_referer", video_id))
        video = yt_policy.decide_video(conn, device, video_id, resolver=yt_api.resolve_video)
        return Decision(video.allowed, (row(video.allowed, video.reason, video_id, video.title),))
    return Decision.deny(row(False, "yt_blocked_shape"))


def main() -> int:
    return squid_helper.run("authz_helper", 7, decide)


if __name__ == "__main__":
    raise SystemExit(main())
