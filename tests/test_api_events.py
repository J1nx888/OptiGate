"""GET /api/v1/events (the internal planning notes)."""
from __future__ import annotations

import db
import system_events


def _log(source, severity, message):
    conn = db.get_conn()
    try:
        system_events.log_event(conn, source, severity, message)
    finally:
        conn.close()


def test_events_newest_first_with_utc_iso_timestamps(signed_in):
    _log("technitium_sync", "error", "first")
    _log("technitium_sync", "recovery", "second")
    body = signed_in.get("/api/v1/events").get_json()
    assert [e["message"] for e in body["items"]] == ["second", "first"]
    assert body["items"][0]["ts"].endswith("Z")
    assert body["limit"] == 200
    # Exactly these keys (the stored `detail` column is not sent).
    assert set(body["items"][0]) == {"id", "ts", "source", "severity", "message"}
    assert body["items"][0]["severity"] == "recovery"


def test_an_old_space_separated_timestamp_is_normalised(signed_in):
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO system_events (ts, source, severity, message) VALUES ('2026-01-15 17:30:05', 's', 'info', 'm')"
    )
    conn.close()
    assert signed_in.get("/api/v1/events").get_json()["items"][0]["ts"] == "2026-01-15T17:30:05Z"


def test_events_are_capped_at_the_display_limit(signed_in, monkeypatch):
    import services.events as events_service
    monkeypatch.setattr(events_service, "EVENT_DISPLAY_LIMIT", 3)
    for i in range(5):
        _log("x", "info", str(i))
    body = signed_in.get("/api/v1/events").get_json()
    assert [e["message"] for e in body["items"]] == ["4", "3", "2"]
    assert body["limit"] == 3


def test_no_events_is_an_empty_list(signed_in):
    assert signed_in.get("/api/v1/events").get_json() == {"items": [], "limit": 200}


def test_events_need_a_session(api_client):
    assert api_client.get("/api/v1/events").status_code == 401


def test_the_classic_events_address_opens_the_new_page(signed_in):
    """The classic page is gone (the internal planning notes); its address redirects."""
    resp = signed_in.get("/events")
    assert resp.status_code == 302 and resp.headers["Location"] == "/app/events"
