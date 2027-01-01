"""dashboard/services/watch_viewer.py: who is watching and whether an
integration's Watch section plays for them, checked over a made-up
integration so another one gets the same checks by registering a section."""
from __future__ import annotations

import pytest

import db
import integration_folders
import yt_policy
from services import watch_viewer, youtube_watch
from services.result import ServiceError

IP = "192.168.1.200"


@pytest.fixture
def example(monkeypatch):
    """An "exampletv" section whose switch and block are plain sets."""
    state = {"on": set(), "blocked": {}}
    sections = dict(watch_viewer._SECTIONS)
    monkeypatch.setattr(watch_viewer, "_SECTIONS", sections)
    watch_viewer.register(watch_viewer.WatchSection(
        key="exampletv",
        switched_on=lambda conn, device: device["id"] in state["on"],
        block_reason=lambda conn, device: state["blocked"].get(device["id"]),
        not_on=("watch.ex_not_on", "ExampleTV isn't on for {name}."),
        blocked=("watch.ex_blocked", "ExampleTV isn't available right now."),
    ))
    return state


def _device(conn, *, bump=True, person=True):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('ava', 'Ava', 'x', ?)",
        (db.now_iso(),),
    ).lastrowid if person else None
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, label, bump_enabled, is_authenticated, created_at) "
        "VALUES ('aa:bb:cc:dd:50:01', ?, 'Tablet', ?, 1, ?)", (uid, int(bump), db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, 'aa:bb:cc:dd:50:01', ?, ?, ?, 'active_scan', 1)", (did, IP, db.now_iso(), db.now_iso()),
    )
    return did


def _refusal(conn, key="exampletv"):
    viewer = watch_viewer.resolve_viewer(conn, IP)
    found = watch_viewer.access(conn, viewer, key) if viewer is not None else None
    with pytest.raises(ServiceError) as caught:
        watch_viewer.require_curated(viewer, found)
    return caught.value


def test_an_unknown_address_is_no_viewer(conn, example):
    assert watch_viewer.resolve_viewer(conn, IP) is None
    assert watch_viewer.resolve_viewer(conn, None) is None
    assert _refusal(conn).code == "watch.unknown_device"
    assert watch_viewer.availability(conn, None)["exampletv"] == {
        "available": False, "reason": "unknown", "blocked_by": None}


def test_the_viewer_is_the_device_and_its_person(conn, example):
    did = _device(conn)
    viewer = watch_viewer.resolve_viewer(conn, IP)
    assert viewer.device["id"] == did and viewer.name == "Ava" and viewer.bump_ok
    assert viewer.requester == (viewer.user["id"], None)


def test_a_device_without_a_person_is_named_and_recorded_by_the_device(conn, example):
    did = _device(conn, person=False)
    viewer = watch_viewer.resolve_viewer(conn, IP)
    assert viewer.name == "Tablet" and viewer.requester == (None, did)


def test_each_refusal_in_order_uses_the_sections_own_wording(conn, example):
    did = _device(conn, bump=False)
    example["blocked"][did] = ("schedule", "School")
    error = _refusal(conn)
    assert (error.code, error.params) == ("watch.ex_not_on", {"name": "Ava"})

    example["on"].add(did)
    assert _refusal(conn).code == "watch.needs_bump"

    conn.execute("UPDATE devices SET bump_enabled = 1 WHERE id = ?", (did,))
    error = _refusal(conn)
    assert (error.code, error.text) == ("watch.ex_blocked", "ExampleTV isn't available right now.")
    assert watch_viewer.availability(conn, watch_viewer.resolve_viewer(conn, IP))["exampletv"] == {
        "available": False, "reason": "blocked_now", "blocked_by": {"kind": "schedule", "name": "School"}}

    del example["blocked"][did]
    viewer = watch_viewer.resolve_viewer(conn, IP)
    assert watch_viewer.require_curated(viewer, watch_viewer.access(conn, viewer, "exampletv")) is viewer
    assert watch_viewer.availability(conn, viewer)["exampletv"]["available"] is True


def test_availability_reports_every_section_independently(conn, example):
    """ExampleTV switched on, YouTube not: one plays, the other says why."""
    did = _device(conn)
    example["on"].add(did)
    found = watch_viewer.availability(conn, watch_viewer.resolve_viewer(conn, IP))
    # A folder's own section (the repository's) is its own tests' business.
    assert set(found) - set(integration_folders.FOLDERS.names()) == {"youtube", "exampletv"}
    assert found["exampletv"]["available"] and found["youtube"]["reason"] == "not_curated"


def test_youtubes_section_matches_its_own_viewer(conn):
    """The registered YouTube section and youtube_watch's Viewer agree."""
    did = _device(conn)
    db.set_setting(conn, "yt_enabled", "1")
    conn.execute("UPDATE users SET youtube_stage = 'curated' WHERE id = "
                 "(SELECT user_id FROM devices WHERE id = ?)", (did,))
    viewer = youtube_watch.resolve_viewer(conn, IP)
    assert viewer.stage == yt_policy.STAGE_CURATED
    assert watch_viewer.access(conn, viewer, "youtube") == viewer.access
    assert youtube_watch.require_curated(viewer) is viewer


def test_an_unknown_section_is_refused(conn):
    with pytest.raises(KeyError):
        watch_viewer.section("nope")
