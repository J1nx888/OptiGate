"""common/yt_policy.py: stages, approvals, the per-video decision and
the embed domain row."""
from __future__ import annotations

import pytest

import db
import integration_registry
import yt_policy
from yt_policy import VideoDecision

VID = "aqz-KE-bpKQ"
CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"


def _user(conn, name="kid", **cols):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name, db.now_iso()),
    ).lastrowid
    for column, value in cols.items():
        conn.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (value, uid))
    return uid


def _device(conn, *, user_id=None, group_id=None, mac="aa:bb:cc:00:00:01"):
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, group_id, created_at) VALUES (?, ?, ?, ?)",
        (mac, user_id, group_id, db.now_iso()),
    ).lastrowid
    return conn.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()


def _channel(conn, channel_id=CH, *, everyone=0):
    conn.execute(
        "INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Blender', ?, ?)",
        (channel_id, everyone, db.now_iso()),
    )


def _video(conn, video_id=VID, *, channel_id=CH, is_short=0, everyone=0, embeddable=1):
    conn.execute(
        "INSERT INTO yt_videos (video_id, channel_id, title, is_short, everyone, embeddable, last_synced_at) "
        "VALUES (?, ?, 'Big Buck Bunny', ?, ?, ?, ?)",
        (video_id, channel_id, is_short, everyone, embeddable, db.now_iso()),
    )


def test_nobody_is_affected_while_the_household_switch_is_off(conn):
    uid = _user(conn, youtube_stage="curated")
    device = _device(conn, user_id=uid)
    assert integration_registry.enabled(conn, integration_registry.YOUTUBE) is False
    assert yt_policy.effective_stage(conn, device) is None
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert yt_policy.effective_stage(conn, device) == "curated"
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    assert yt_policy.effective_stage(conn, device) is None


def test_only_the_persons_switch_counts_never_a_legacy_stage(conn):
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    on = _user(conn, youtube_stage="curated")
    off = _user(conn, "other")
    legacy = _user(conn, "legacy", youtube_stage="kids")
    assert yt_policy.effective_stage(conn, _device(conn, user_id=on)) == "curated"
    assert yt_policy.effective_stage(conn, _device(conn, user_id=off, mac="m2")) is None
    assert yt_policy.effective_stage(conn, _device(conn, user_id=legacy, mac="m3")) is None
    assert yt_policy.effective_stage(conn, _device(conn, mac="m4")) is None, "no person: out of scope"


@pytest.mark.parametrize("bump_ok,blocked_now,expected_embed", [
    (True, False, False), (False, False, True), (True, True, True),
])
def test_dns_deny_hosts_for_a_switched_on_person(bump_ok, blocked_now, expected_embed):
    hosts = yt_policy.dns_deny_hosts("curated", bump_ok, blocked_now)
    assert {"youtube.com", "www.youtube.com", "m.youtube.com",
            "music.youtube.com", "youtube.googleapis.com", "www.youtubeeducation.com"} <= set(hosts)
    assert (yt_policy.EMBED_HOST in hosts) is expected_embed
    # Only YouTube itself is ever denied: nothing YouTube Kids or the apps need.
    assert not any("youtubekids" in host for host in hosts)
    assert not {"s.youtube.com", "youtubei.googleapis.com", "jnn-pa.googleapis.com",
                "kidsmanagement-pa.googleapis.com"} & set(hosts)


@pytest.mark.parametrize("stage", [None, "kids", "off", "app", "bogus"])
def test_dns_deny_hosts_is_empty_for_anyone_not_switched_on(stage):
    assert yt_policy.dns_deny_hosts(yt_policy.normalize_stage(stage), True) == ()


def test_the_embed_domain_exists_only_while_the_integration_is_on_and_used(conn):
    def exists():
        return conn.execute("SELECT COUNT(*) FROM domains WHERE pattern = ?",
                            (yt_policy.EMBED_DOMAIN_PATTERN,)).fetchone()[0] == 1

    uid = _user(conn, youtube_stage="curated")
    assert yt_policy.sync_embed_domain(conn) is False and not exists(), "household switch off"
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    assert yt_policy.sync_embed_domain(conn) is True and exists()
    conn.execute("UPDATE users SET youtube_stage = NULL WHERE id = ?", (uid,))
    assert yt_policy.sync_embed_domain(conn) is False and not exists(), "on, but nobody uses it"
    conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = ?", (uid,))
    yt_policy.sync_embed_domain(conn)
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    assert yt_policy.sync_embed_domain(conn) is False and not exists(), "switched off again"


@pytest.mark.parametrize("axis", ["everyone", "user", "group", "device"])
def test_channel_approval_on_each_axis(conn, axis):
    uid = _user(conn)
    gid = conn.execute("INSERT INTO groups (name, created_at) VALUES ('G', ?)", (db.now_iso(),)).lastrowid
    device = _device(conn, user_id=uid) if axis != "group" else _device(conn, group_id=gid)
    _channel(conn, everyone=int(axis == "everyone"))
    if axis == "user":
        conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES (?, ?)", (CH, uid))
    if axis == "group":
        conn.execute("INSERT INTO yt_channel_groups (channel_id, group_id) VALUES (?, ?)", (CH, gid))
    if axis == "device":
        conn.execute("INSERT INTO yt_channel_devices (channel_id, device_id) VALUES (?, ?)", (CH, device["id"]))
    assert yt_policy.approved_for(conn, "channel", CH, device)
    assert yt_policy.approved_ids(conn, "channel", device) == {CH}


def test_a_channel_approved_for_someone_else_is_not_approved(conn):
    other = _user(conn, "other")
    _channel(conn)
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES (?, ?)", (CH, other))
    assert not yt_policy.approved_for(conn, "channel", CH, _device(conn, user_id=_user(conn)))


def test_decide_video_order(conn):
    device = _device(conn, user_id=_user(conn))
    assert yt_policy.decide_video(conn, device, "bad") == VideoDecision(False, "yt_blocked_shape")
    assert yt_policy.decide_video(conn, device, VID) == VideoDecision(False, "yt_not_approved")
    _video(conn)
    assert yt_policy.decide_video(conn, device, VID).reason == "yt_not_approved"
    _channel(conn, everyone=1)
    assert yt_policy.decide_video(conn, device, VID) == VideoDecision(True, "yt_channel_approved", "Big Buck Bunny")
    conn.execute("UPDATE yt_videos SET everyone = 1")
    assert yt_policy.decide_video(conn, device, VID).reason == "yt_video_approved"


@pytest.mark.parametrize("is_short,person,channel,allowed", [
    (1, 0, 0, False), (None, 0, 1, False),   # the person's Shorts are off
    (1, 1, 0, False), (None, 1, 0, False),   # on for the person, but not for this channel
    (1, 1, 1, True), (None, 1, 1, True),     # on for both
    (0, 0, 0, True),                         # a regular video needs neither
])
def test_shorts_from_an_approved_channel_need_the_persons_and_the_channels_option(
    conn, is_short, person, channel, allowed
):
    device = _device(conn, user_id=_user(conn, yt_include_shorts=person))
    _channel(conn, everyone=1)
    conn.execute("UPDATE yt_channels SET include_shorts = ?", (channel,))
    _video(conn, is_short=is_short)
    decision = yt_policy.decide_video(conn, device, VID)
    assert decision.allowed is allowed
    if not allowed:
        assert decision.reason == "yt_short_not_included"


def test_a_directly_approved_short_is_always_allowed(conn):
    device = _device(conn, user_id=_user(conn))
    _video(conn, is_short=1, everyone=1)
    assert yt_policy.decide_video(conn, device, VID).allowed


def test_resolver_is_used_only_for_an_unknown_video_and_its_failures_fail_closed(conn):
    device = _device(conn, user_id=_user(conn))
    _channel(conn, everyone=1)

    def found(c, video_id):
        _video(c, video_id)
        return c.execute("SELECT * FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()

    def boom(c, video_id):
        raise RuntimeError("quota")

    assert yt_policy.decide_video(conn, device, "dQw4w9WgXcQ", resolver=boom).reason == "yt_resolution_failed"
    assert yt_policy.decide_video(conn, device, "dQw4w9WgXcQ", resolver=lambda c, v: None).reason == "yt_not_approved"
    assert yt_policy.decide_video(conn, device, VID, resolver=found).allowed


def test_ensure_embed_domain_creates_then_repairs_the_row(conn):
    first = yt_policy.ensure_embed_domain(conn)
    conn.execute("UPDATE domains SET mode = 'splice', protected = 0 WHERE id = ?", (first,))
    assert yt_policy.ensure_embed_domain(conn) == first
    row = conn.execute("SELECT * FROM domains WHERE id = ?", (first,)).fetchone()
    assert (row["pattern"], row["mode"], row["is_global"], row["protected"], row["kind"]) == (
        yt_policy.EMBED_DOMAIN_PATTERN, "bump", 1, 1, "generic")


def test_int_settings_default_and_clamp(conn):
    assert yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING) == 5
    db.set_setting(conn, yt_policy.SEARCH_RETENTION_SETTING, "99")
    assert yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING) == 30
    db.set_setting(conn, yt_policy.SEARCH_RETENTION_SETTING, "junk")
    assert yt_policy.int_setting(conn, yt_policy.SEARCH_RETENTION_SETTING) == 5


def test_the_block_list_beats_every_approval(conn):
    """A blocked video, or any video of a blocked channel, is denied even
    when approved directly or through its channel."""
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    device = _device(conn, user_id=_user(conn))
    _channel(conn, everyone=1)
    _video(conn, everyone=1)
    assert yt_policy.decide_video(conn, device, VID).allowed
    conn.execute("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('video', ?, 'x', ?)",
                 (VID, db.now_iso()))
    assert yt_policy.decide_video(conn, device, VID) == VideoDecision(False, "yt_blocked_by_parent", "Big Buck Bunny")
    conn.execute("DELETE FROM yt_blocked")
    conn.execute("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'x', ?)",
                 (CH, db.now_iso()))
    assert yt_policy.decide_video(conn, device, VID).reason == "yt_blocked_by_parent"
    # A video the cache doesn't know: blocked once the lookup names its channel.
    other = "YE7VzlLtp-4"

    def resolver(c, video_id):
        _video(c, video_id)
        return c.execute("SELECT * FROM yt_videos WHERE video_id = ?", (video_id,)).fetchone()

    assert yt_policy.decide_video(conn, device, other, resolver=resolver).reason == "yt_blocked_by_parent"


@pytest.mark.parametrize("videos, shorts, person, expect", [
    # (channel videos, channel Shorts, person Shorts) -> allowed for (regular, a Short, not yet known)
    (1, 0, 1, (True, False, False)),
    (1, 1, 1, (True, True, True)),
    (0, 1, 1, (False, True, False)),
    (0, 1, 0, (False, False, False)),
    (1, 1, 0, (True, False, False)),
])
def test_a_channel_can_be_approved_for_videos_shorts_or_both(conn, videos, shorts, person, expect):
    """Owner request 2026-10-03: a channel approved for its Shorts only."""
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    device = _device(conn, user_id=_user(conn, yt_include_shorts=person))
    _channel(conn, everyone=1)
    conn.execute("UPDATE yt_channels SET include_videos = ?, include_shorts = ?", (videos, shorts))
    got = []
    for video_id, is_short in (("regularAAAA", 0), ("shortBBBBBB", 1), ("unknownCCCC", None)):
        _video(conn, video_id, is_short=is_short)
        got.append(yt_policy.decide_video(conn, device, video_id).allowed)
    assert tuple(got) == expect
    if (videos, shorts, person) == (0, 1, 1):
        assert yt_policy.decide_video(conn, device, "regularAAAA").reason == "yt_video_not_included"


@pytest.mark.parametrize("state", ["live", "upcoming", "ended"])
def test_a_stream_plays_only_where_the_channels_live_streams_are_on(conn, state):
    """internal #171: whatever the channel's videos/Shorts choice says."""
    device = _device(conn, user_id=_user(conn))
    _channel(conn, everyone=1)
    _video(conn)
    conn.execute("UPDATE yt_videos SET live_state = ?", (state,))

    decision = yt_policy.decide_video(conn, device, VID)
    assert (decision.allowed, decision.reason) == (False, "yt_live_not_included")

    conn.execute("UPDATE yt_channels SET include_videos = 0, include_shorts = 1")
    conn.execute("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    assert yt_policy.decide_video(conn, device, VID) == VideoDecision(True, "yt_channel_approved", "Big Buck Bunny")


def test_live_on_for_one_person_never_plays_a_stream_for_another(conn):
    """internal #310: live streams are per person, like the channel itself."""
    sam = _device(conn, user_id=_user(conn, "sam"))
    alex = _device(conn, user_id=_user(conn, "alex"), mac="aa:bb:cc:00:00:02")
    _channel(conn, everyone=1)
    _video(conn)
    conn.execute("UPDATE yt_videos SET live_state = 'live'")
    conn.execute("INSERT INTO yt_live_access (channel_id) VALUES (?)", (CH,))
    conn.execute("INSERT INTO yt_live_users (channel_id, user_id) VALUES (?, ?)", (CH, sam["user_id"]))

    assert yt_policy.decide_video(conn, sam, VID).allowed is True
    assert yt_policy.decide_video(conn, alex, VID).reason == "yt_live_not_included"


def test_live_on_without_the_channel_plays_nothing(conn):
    device = _device(conn, user_id=_user(conn))
    _channel(conn)
    _video(conn)
    conn.execute("UPDATE yt_videos SET live_state = 'live'")
    conn.execute("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    assert yt_policy.decide_video(conn, device, VID).reason == "yt_not_approved"


def test_a_directly_approved_stream_plays_without_the_live_switch(conn):
    device = _device(conn, user_id=_user(conn))
    _video(conn, everyone=1)
    conn.execute("UPDATE yt_videos SET live_state = 'live'")
    assert yt_policy.decide_video(conn, device, VID).reason == "yt_video_approved"
