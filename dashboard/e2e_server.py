"""Test-only launcher for Playwright (the internal planning notes):
serves the dashboard app on 127.0.0.1 with a throwaway database and the
built SPA, without dashboard.main()'s background threads (DNS report sync,
category catalog download, captive portal, TLS maintainer), so an e2e run
never reaches the network. Never used in production; not referenced by any
Dockerfile. The credentials below are e2e-only test values."""
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "common"))
sys.path.insert(0, str(REPO / "dashboard"))

work = Path(tempfile.mkdtemp(prefix="optigate_e2e_"))
os.environ.setdefault("OG_DB_PATH", str(work / "e2e.db"))
os.environ.setdefault("OG_CA_CERT_PATH", str(work / "ca_cert.pem"))
os.environ.setdefault("OG_SECRETS_KEY_PATH", str(work / "stored-secrets.key"))
os.environ.setdefault("OG_SPA_DIST", str(REPO / "spa" / "dist"))
os.environ.setdefault("DASHBOARD_USER", "admin")
os.environ.setdefault("DASHBOARD_PASSWORD", "e2e-password-123")
os.environ["LOCAL_NETWORK"] = ""
for _name, _folder in (("SAFETY_MEDIA_DIR", "safety-media"), ("SAFETY_KEYS_DIR", "safety-keys")):
    (work / _folder).mkdir()
    os.environ.setdefault(_name, str(work / _folder))

# The host's upgrade service (internal #749), as it leaves things after an upgrade
# to 2.0.1 failed: the card shows the failure and offers Go back.
(work / "upgrade").mkdir()
(work / "upgrade-request").mkdir()
os.environ.setdefault("OG_UPGRADE_DIR", str(work / "upgrade"))
os.environ.setdefault("OG_UPGRADE_REQUEST_DIR", str(work / "upgrade-request"))
(work / "upgrade" / "installed.json").write_text(json.dumps(
    {"version": "2.0.0", "commit": "c" * 40, "repository": "https://github.com/J1nx888/OptiGate.git"}))
(work / "upgrade" / "status.json").write_text(json.dumps(
    {"request_id": "b" * 32, "action": "upgrade", "from_version": "2.0.0", "to_version": "2.0.1",
     "phase": "failed", "detail": "setup.sh stopped with an error (exit 1)", "log_tail": ["Building dashboard"],
     "started_at": "2026-12-20T15:00:00Z", "updated_at": "2026-12-20T15:20:00Z"}))
(work / "upgrade" / "go_back.json").write_text(json.dumps(
    {"to_version": "2.0.0", "from_version": "2.0.1",
     "taken_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}))

import dashboard  # noqa: E402  (env first)
from services import dns_explain  # noqa: E402
from waitress import serve  # noqa: E402


class _AllowingDnsApp:
    """The OptiGate DNS App's explain query as an e2e run sees it: no Technitium runs, and no list of its own blocks
    anything, so every name is allowed (dns_explain.ExplainLookup's shape)."""

    def ask(self, request, client):
        return [
            b"v=1", b"policy=none", b"name=" + request.name.encode("ascii"), b"qtype=" + request.qtype.encode("ascii"),
            b"client=" + (client.address or dns_explain.UNKNOWN_CLIENT).encode("ascii"), b"kind=allow", b"step=13",
        ]




def _no_network(*_args, **_kwargs):
    raise urllib.error.URLError("an e2e run has no network")


# Whatever the code asks an outside service for fails as if unplugged.
urllib.request.OpenerDirector.open = _no_network
dns_explain.ExplainLookup.from_env = classmethod(lambda cls, timeout=dns_explain.QUERY_TIMEOUT: _AllowingDnsApp())


def seed_report(tag: str) -> None:
    """Report rows for e2e/report.spec.ts: a kid rep-<tag> with one blocked,
    one allowed and one pending row, and one filter-list block the Report hides.
    Also an hour of counted DNS lookups, for the traffic figures. The proxy writes access_log in
    production; nothing in the dashboard can, so the spec can't make them
    through the API. Asked for by the spec itself (see _seed_route below),
    once per attempt, so a retry or a second run starts from fresh rows
    (internal #161)."""
    import auth
    import db
    import traffic_counts

    conn = db.get_conn()
    try:
        user_id = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
            (f"rep-{tag}", f"Report kid {tag}", auth.hash_password("e2e-kid-pw"), db.now_iso()),
        ).lastrowid
        tally = traffic_counts.Tally()
        for kind, name, lookups in (
            (traffic_counts.ALLOWED, "", 880), (traffic_counts.UNWANTED, "AdGuard DNS filter", 120),
            (traffic_counts.OWN_RULE, "Games", 40), (traffic_counts.OWN_RULE, "", 6),
        ):
            for _ in range(lookups):
                tally.add(db.now_iso(), None, kind, name)
        tally.save(conn)
        rows = [
            (f"blocked.{tag}.e2e.example", 0, "domain_not_assigned", None),
            (f"ok.{tag}.e2e.example", 1, "user_domain", None),
            (f"asked.{tag}.e2e.example", 0, "domain_not_assigned", db.now_iso()),
            (f"ads.{tag}.e2e.example", 0, "dns_native_filter_deny", None),
        ]
        for domain, allowed, reason, requested in rows:
            conn.execute(
                "INSERT INTO access_log (ts, user_id, username, domain, allowed, reason, approval_requested_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (db.now_iso(), user_id, f"rep-{tag}", domain, allowed, reason, requested),
            )
    finally:
        conn.close()


def seed_old_device(tag: str) -> None:
    """One device last seen 90 days ago, labelled "E2E old tablet <tag>", for
    the Settings page's outdated-device cleanup (e2e/settings.spec.ts).
    Bindings come from network discovery; nothing in the API writes them.
    Asked for by the spec, once per attempt, like seed_report."""
    import secrets

    import db

    mac = "aa:bb:cc:" + ":".join(f"{byte:02x}" for byte in secrets.token_bytes(3))
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)",
            (mac, f"E2E old tablet {tag}", db.now_iso()),
        )
        seen = db.iso_secs_ago(90 * 86400)
        conn.execute(
            "INSERT INTO device_bindings (mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
            "VALUES (?, '192.168.1.200', ?, ?, 'snapshot')",
            (mac, seen, seen),
        )
    finally:
        conn.close()


def seed_watch() -> None:
    """E2E_SEED=...watch...: a Curated kid on 127.0.0.1 (the e2e client),
    one approved channel with two videos and a Short, saved search
    results, a stub IFrame API, and today's quota marked used up so search
    can never reach the network."""
    import db
    import yt_api
    import yt_policy

    conn = db.get_conn()
    try:
        now = db.now_iso()
        uid = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, youtube_stage, yt_search_enabled, created_at) "
            "VALUES ('watchkid', 'Watch Kid', 'x', 'curated', 1, ?)", (now,),
        ).lastrowid
        did = conn.execute(
            "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
            "VALUES ('02:00:00:77:77:01', 'Watch tablet', ?, 1, 1, ?)", (uid, now),
        ).lastrowid
        conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
            "VALUES (?, '02:00:00:77:77:01', '127.0.0.1', ?, ?, 'snapshot', 1)", (did, now, now),
        )
        channel = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
        conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'E2E Channel', 1, ?)",
                     (channel, now))
        for video_id, title, short in (("aqz-KE-bpKQ", "E2E Bunny", 0), ("YE7VzlLtp-4", "E2E Elephants", 0),
                                       ("e2eShort001", "E2E Short", 1)):
            conn.execute(
                "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, "
                "published_at, last_synced_at) VALUES (?, ?, 'E2E Channel', ?, ?, 1, ?, ?)",
                (video_id, channel, title, short, now, now),
            )
        # A back catalogue long enough to need several pages (internal #154).
        for n in range(150):
            conn.execute(
                "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, "
                "published_at, last_synced_at) VALUES (?, ?, 'E2E Channel', ?, 0, 1, ?, ?)",
                (f"e2eOld{n:05d}", channel, f"E2E Old video {n}", f"2020-01-01T00:{n // 60:02d}:{n % 60:02d}Z", now),
            )
        conn.execute(
            "INSERT INTO yt_search_items (video_id, title, channel_id, channel_title, last_seen_at) "
            "VALUES ('e2eSaved001', 'E2E Saved Robots', 'UCe2eOther0000000000000a', 'Other Channel', ?)", (now,),
        )
        import stored_secrets

        stored_secrets.set_secret(conn, yt_policy.API_KEY_SETTING, "AIza" + "e" * 35)
        db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
        db.set_setting(conn, yt_policy.QUOTA_EXHAUSTED_SETTING, yt_api.quota_day())
        db.set_setting(conn, yt_policy.SEARCH_EXHAUSTED_SETTING, yt_api.quota_day())
        stub = (
            "window.YT={Player:function(el,o){var f=document.createElement('div');f.id=typeof el==='string'?el:el.id;"
            "f.setAttribute('data-video',o.videoId);var p=this;var vid=o.videoId;"
            "p.getVideoData=function(){return {video_id:vid,title:'',author:''}};"
            "p.getCurrentTime=function(){return 1};p.playVideo=function(){o.events.onStateChange({data:1,target:p})};"
            "p.pauseVideo=function(){o.events.onStateChange({data:2,target:p})};p.stopVideo=function(){};"
            "p.loadVideoById=function(v){vid=v;o.events.onStateChange({data:1,target:p})};p.destroy=function(){};"
            "setTimeout(function(){o.events.onReady&&o.events.onReady({target:p});p.playVideo()},0)},"
            "PlayerState:{PLAYING:1,PAUSED:2,ENDED:0}};"
            "window.onYouTubeIframeAPIReady&&window.onYouTubeIframeAPIReady();"
        )
        for name in ("iframe_api.js", "www-widgetapi.js"):
            conn.execute("INSERT INTO yt_assets (name, body, source_url, fetched_at) VALUES (?, ?, 'e2e', ?)",
                         (name, stub.encode(), now))
    finally:
        conn.close()


def seed_kids(tag: str) -> None:
    """For e2e/kids.spec.ts: a category kids-<tag> blocked for the Watch
    Kid, holding games-<tag>.example, so the Kids Dashboard has a site to
    find blocked and ask a parent for. Asked for by the spec, once per
    attempt, like seed_report."""
    import db

    conn = db.get_conn()
    try:
        now = db.now_iso()
        category = conn.execute(
            "INSERT INTO categories (name, created_at) VALUES (?, ?)", (f"kids-{tag}", now),
        ).lastrowid
        conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
            (category, f"games-{tag}\\.example", now),
        )
        db.bump_category_domains_version(conn, category)
        conn.execute(
            "INSERT INTO category_users (category_id, user_id) SELECT ?, id FROM users WHERE username = 'watchkid'",
            (category,),
        )
        conn.commit()
    finally:
        conn.close()


def seed_news(tag: str) -> None:
    """For e2e/kids.spec.ts: a "New for you" entry for the Watch Kid
    (internal #224), under the spec's own channel id and title so parallel runs
    don't share a row."""
    import db
    import integration_registry
    from integration_news import IntegrationNews

    conn = db.get_conn()
    try:
        kid = conn.execute("SELECT id FROM users WHERE username = 'watchkid'").fetchone()[0]
        IntegrationNews.record(conn, integration_registry.YOUTUBE, [kid], "channel", f"UCnews{tag}",
                               f"News {tag}", note="Have fun")
        conn.commit()
    finally:
        conn.close()


def seed_approved(tag: str) -> None:
    """For e2e/kids.spec.ts: a video approved for the Watch Kid alone
    (internal #226), under the spec's own id and title so parallel runs don't
    share a row. Undated, so it sorts after every other video. Recorded
    as news too, as a parent's approval is."""
    import db
    import integration_registry
    from integration_news import IntegrationNews

    conn = db.get_conn()
    try:
        kid = conn.execute("SELECT id FROM users WHERE username = 'watchkid'").fetchone()[0]
        conn.execute(
            "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, approved_at, "
            "last_synced_at) VALUES (?, 'UCe2eother', 'Other', ?, 0, 1, ?, ?)",
            (f"e2eA{tag}", f"Approved {tag}", db.now_iso(), db.now_iso()),
        )
        conn.execute("INSERT INTO yt_video_users (video_id, user_id) VALUES (?, ?)", (f"e2eA{tag}", kid))
        IntegrationNews.record(conn, integration_registry.YOUTUBE, [kid], "video", f"e2eA{tag}", f"Approved {tag}")
        conn.commit()
    finally:
        conn.close()


def seed_live(tag: str) -> None:
    """For e2e/youtube-live.spec.ts (internal #310): a channel for everyone,
    "Live <tag>", with its live streams off, one stream on air and one
    coming up. A look for its streams is marked as just made, so the
    page's "Check for live streams" answers from these rows and never
    reaches the network."""
    import db

    digits = re.sub(r"\D", "", tag)[-6:].rjust(6, "0")
    channel = ("UCe2elive" + digits).ljust(24, "x")
    conn = db.get_conn()
    try:
        now = db.now_iso()
        conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at, last_synced_at, banner_url) "
                     "VALUES (?, ?, 1, ?, ?, '')", (channel, f"Live {tag}", now, now))
        for prefix, state, title in (("lv", "live", "Launch day"), ("up", "upcoming", "Ask an astronaut")):
            conn.execute(
                "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, "
                "published_at, last_synced_at, live_state, live_starts_at) VALUES (?, ?, ?, ?, 0, 1, ?, ?, ?, ?)",
                (f"{prefix}{digits}abc", channel, f"Live {tag}", f"{title} {tag}", now, now, state, now),
            )
        conn.execute("INSERT INTO yt_live_checks (channel_id, checked_at) VALUES (?, ?)", (channel, now))
        conn.commit()
    finally:
        conn.close()


def _quartered_png() -> bytes:
    """A 40 by 20 picture: red and green over blue and white, so its rotation shows."""
    import zlib

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return len(payload).to_bytes(4, "big") + kind + payload + zlib.crc32(kind + payload).to_bytes(4, "big")

    red, green, blue, white = bytes((255, 0, 0)), bytes((0, 255, 0)), bytes((0, 0, 255)), bytes((255, 255, 255))
    rows = [left * 20 + right * 20 for left, right in ((red, green), (blue, white)) for _ in range(10)]
    size = (40).to_bytes(4, "big") + (20).to_bytes(4, "big")
    return (bytes((137, 80, 78, 71, 13, 10, 26, 10)) + chunk(b"IHDR", size + bytes((8, 2, 0, 0, 0)))
            + chunk(b"IDAT", zlib.compress(b"".join(bytes(1) + row for row in rows))) + chunk(b"IEND", b""))


def _managed_phone(conn, tag: str) -> tuple[int, int]:
    """"E2E phone <tag>", managed and scanning: its device and managed ids."""
    import secrets

    import db

    now = db.now_iso()
    mac = "aa:bb:cd:" + ":".join(f"{byte:02x}" for byte in secrets.token_bytes(3))
    device = conn.execute("INSERT INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)",
                          (mac, f"E2E phone {tag}", now)).lastrowid
    conn.execute("INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (?, ?, ?, ?)",
                 (device, f"10.214.{secrets.randbelow(250) + 1}.{secrets.randbelow(250) + 1}",
                  secrets.token_hex(16), now))
    managed = conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, safety_scan) "
        "VALUES (?, ?, '1.0', ?, 1)", (device, secrets.token_hex(16), now)).lastrowid
    return device, managed


def seed_words(tag: str) -> None:
    """"Words kid <tag>" with a managed phone "E2E phone <tag>" that reads words: an opened alert for some in a
    picture, and three, opened too, for texts with Riley (opened: a new one would put a banner on every other
    spec's page)."""
    import json
    from datetime import datetime, timedelta, timezone

    import auth
    import db

    conn = db.get_conn()
    try:
        now = db.now_iso()
        user = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (f"words-{tag}", f"Words kid {tag}", auth.hash_password("e2e-kid-pw"), now)).lastrowid
        device, managed = _managed_phone(conn, tag)
        conn.execute("UPDATE devices SET user_id = ?, is_authenticated = 1 WHERE id = ?", (user, device))
        record = {
            "name": "made-up.png", "folder": "Pictures/", "flagged_by": "words", "categories": ["self_harm", "bullying"],
            "words": "a line before\n<i>you</i> should not be here\na line after",
            "flagged_lines": ["<i>you</i> should not be here"],
        }
        conn.execute("INSERT INTO managed_safety_alerts (managed_device_id, kind, category, confidence, record, found_at, "
                     "received_at, phone_alert_id, opened_at) VALUES (?, 'other_flag', 'self_harm', 'possible', ?, ?, ?, "
                     "'words', ?)", (managed, json.dumps(record), now, now, now))
        for number in range(1, 4):
            sent = datetime.now(timezone.utc) - timedelta(hours=number)
            text = {"message": True, "source": "sms", "direction": "in", "party": "Riley",
                    "text": f"made-up text {number}", "sent_ms": int(sent.timestamp() * 1000),
                    "categories": ["bullying"], "flagged_by": "words"}
            conn.execute("INSERT INTO managed_safety_alerts (managed_device_id, kind, category, confidence, record, "
                         "found_at, received_at, phone_alert_id, opened_at) VALUES (?, 'other_flag', 'bullying', "
                         "'possible', ?, ?, ?, ?, ?)", (managed, json.dumps(text), sent.isoformat(), now, f"text{number}", now))
        heartbeat = {"safety_state": "scanning", "safety_models": [
            {"model": "ocr", "state": "ready", "reason": None, "received": None, "size": None}]}
        conn.execute("UPDATE managed_devices SET heartbeat = ?, heartbeat_at = ? WHERE id = ?",
                     (json.dumps(heartbeat), now, managed))
    finally:
        conn.close()


def seed_home(tag: str) -> None:
    """For e2e/home.spec.ts: "Home kid <tag>" with a managed phone that has
    two apps and a request for more time waiting, a limit partly used, and a
    safety alert nobody opened; and a site the kid asked for."""
    import json

    import auth
    import db
    from services.screen_limits import WEEKDAYS, HouseholdDay

    conn = db.get_conn()
    try:
        now, today = db.now_iso(), HouseholdDay(conn).today().isoformat()
        user = conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at, app_approvals) VALUES (?, ?, ?, ?, 1)",
            (f"home-{tag}", f"Home kid {tag}", auth.hash_password("e2e-kid-pw"), now)).lastrowid
        device, managed = _managed_phone(conn, tag)
        conn.execute("UPDATE devices SET user_id = ?, is_authenticated = 1 WHERE id = ?", (user, device))
        for package, label in ((f"com.example.game{tag}", f"Game {tag}"), (f"com.example.chat{tag}", f"Chat {tag}")):
            conn.execute("INSERT INTO managed_device_apps (managed_device_id, package, label, preloaded, pausable, "
                         "first_seen_at, review) VALUES (?, ?, ?, 0, 1, ?, 0)", (managed, package, label, now))
        conn.executemany("INSERT INTO daily_limits (user_id, weekday, minutes) VALUES (?, ?, 60)",
                         [(user, day) for day in range(WEEKDAYS)])
        conn.execute("UPDATE managed_devices SET usage_access = 1 WHERE id = ?", (managed,))
        conn.execute("INSERT INTO managed_device_usage (managed_device_id, day, package, minutes) VALUES (?, ?, ?, 45)",
                     (managed, today, f"com.example.game{tag}"))
        conn.execute("INSERT INTO time_requests (user_id, device_id, day, created_at) VALUES (?, ?, ?, ?)",
                     (user, device, today, now))
        conn.execute("INSERT INTO managed_safety_alerts (managed_device_id, kind, category, confidence, record, found_at, "
                     "received_at, phone_alert_id) VALUES (?, 'other_flag', 'bullying', 'possible', ?, ?, ?, 'home')",
                     (managed, json.dumps({"name": "made-up.png", "folder": "Pictures/"}), now, now))
        conn.execute("INSERT INTO access_log (ts, user_id, device_id, username, domain, allowed, reason, "
                     "approval_requested_at) VALUES (?, ?, ?, ?, ?, 0, 'domain_not_assigned', ?)",
                     (now, user, device, f"home-{tag}", f"asked.{tag}.e2e.example", now))
    finally:
        conn.close()


def seed_photo(tag: str) -> None:
    """A managed phone "E2E phone <tag>" with three opened safety alerts (opened: a new one would put a banner on
    every other spec's page): weapons with a made-up picture turned a quarter, violence, and the sexual path."""
    import hashlib
    import json

    import db
    from services.safety_media import PART_BYTES, Announced, SafetyMedia

    conn = db.get_conn()
    try:
        now = db.now_iso()
        device, managed = _managed_phone(conn, tag)
        for kind, category in (("other_flag", "weapons"), ("other_flag", "violence"), ("sexual_path", "nudity")):
            conn.execute(
                "INSERT INTO managed_safety_alerts (managed_device_id, kind, category, confidence, record, found_at, "
                "received_at, phone_alert_id, opened_at) VALUES (?, ?, ?, 'possible', ?, ?, ?, ?, ?)",
                (managed, kind, category, json.dumps({"name": "made-up.png", "folder": "DCIM/Camera/"}), now, now,
                 category, now))
        picture = _quartered_png()
        media = SafetyMedia(conn)
        media.begin(managed, device, "weapons", Announced(len(picture), hashlib.sha256(picture).hexdigest(), 6))
        media.receive(managed, device, "weapons", 0, picture[:PART_BYTES])
    finally:
        conn.close()


_ON_REQUEST_SEEDS = {
    "report": seed_report, "old-device": seed_old_device, "kids": seed_kids, "news": seed_news,
    "approved": seed_approved, "live": seed_live, "photo": seed_photo, "words": seed_words,
    "home": seed_home,
}


@dashboard.app.post("/e2e-only/seed/<name>")
def _seed_route(name: str):
    """Data a spec needs and the API can't create, made when the spec asks
    for it, under the spec's own label. This route exists only in this
    launcher (127.0.0.1, throwaway database)."""
    from flask import abort, request

    tag = str((request.get_json(silent=True) or {}).get("tag", ""))
    if name not in _ON_REQUEST_SEEDS or not re.fullmatch(r"[a-z0-9]{1,40}", tag):
        abort(400)
    _ON_REQUEST_SEEDS[name](tag)
    return {"ok": True}


@dashboard.app.post("/e2e-only/forget-failed-logins")
def _forget_failed_logins():
    """e2e/events.spec.ts makes a failed sign-in, and e2e/settings.spec.ts a
    wrong re-check, on purpose. Without this, a spec repeated a few times
    would lock the admin login (5 a minute per address, 10 in 15 minutes for
    the account): the server starts over with fresh limits."""
    from dataclasses import replace

    from webapi.sign_in_limits import AdminSignInLimits

    deps = dashboard.app.extensions["optigate"]
    dashboard.app.extensions["optigate"] = replace(deps, sign_in_limits=AdminSignInLimits.standard())
    return {"ok": True}


if "watch" in os.environ.get("E2E_SEED", "").split(","):
    seed_watch()

serve(dashboard.app, host="127.0.0.1", port=int(os.environ.get("E2E_PORT", "8799")), threads=4)
