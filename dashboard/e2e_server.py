"""Test-only launcher for Playwright (spa/steps/07-testing-strategy.md):
serves the dashboard app on 127.0.0.1 with a throwaway database and the
built SPA, without dashboard.main()'s background threads (AdGuard back-fill,
category catalog download, captive portal, TLS maintainer), so an e2e run
never reaches the network. Never used in production; not referenced by any
Dockerfile. The credentials below are e2e-only test values."""
import os
import re
import sys
import tempfile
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

import dashboard  # noqa: E402  (env first)
from waitress import serve  # noqa: E402


def seed_report(tag: str) -> None:
    """Report rows for e2e/report.spec.ts: a kid rep-<tag> with one blocked,
    one allowed and one pending row, and one AdGuard block the Report hides.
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


_ON_REQUEST_SEEDS = {
    "report": seed_report, "old-device": seed_old_device, "kids": seed_kids, "news": seed_news,
    "approved": seed_approved,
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
    """e2e/events.spec.ts makes a failed sign-in on purpose. Without this, a
    spec repeated a few times in a minute would lock the admin login."""
    from flask import request

    dashboard._ADMIN_LOGIN_LIMITER.clear(request.remote_addr or "unknown")
    return {"ok": True}


if "watch" in os.environ.get("E2E_SEED", "").split(","):
    seed_watch()

serve(dashboard.app, host="127.0.0.1", port=int(os.environ.get("E2E_PORT", "8799")), threads=4)
