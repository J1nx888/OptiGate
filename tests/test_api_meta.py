"""GET /api/v1/meta and /lookups/* (the internal planning notes and 06)."""
from __future__ import annotations

import pytest


@pytest.fixture
def seeded(signed_in):
    """A user, a labelled and an unlabelled device, and a domain."""
    import db
    import matching
    conn = db.get_conn()
    now = db.now_iso()
    conn.execute(
        "INSERT INTO users (id, username, display_name, password_hash, created_at) VALUES (3, 'alex', 'Alex', 'x', ?)",
        (now,),
    )
    conn.execute("INSERT INTO devices (id, mac_address, label, created_at) VALUES (7, 'aa:bb:cc:dd:ee:07', 'Kitchen TV', ?)", (now,))
    conn.execute("INSERT INTO devices (id, mac_address, label, created_at) VALUES (8, 'aa:bb:cc:dd:ee:08', '', ?)", (now,))
    conn.execute(
        "INSERT INTO domains (id, pattern, mode, created_at) VALUES (2, ?, 'splice', ?)",
        (matching.wildcard_to_pattern("*.example.com"), now),
    )
    conn.close()
    return signed_in


def _origin(client, token):
    resp = client.get("/api/v1/lookups/origin", query_string={"from": token})
    assert resp.status_code == 200
    return resp.get_json()


def test_origin_resolves_a_user_to_its_display_name(seeded):
    assert _origin(seeded, "user:3") == {"kind": "user", "id": 3, "name": "Alex"}


def test_origin_uses_the_device_label_or_its_mac(seeded):
    assert _origin(seeded, "device:7")["name"] == "Kitchen TV"
    assert _origin(seeded, "device:8")["name"] == "aa:bb:cc:dd:ee:08"


def test_origin_shows_a_domain_the_way_the_admin_typed_it(seeded):
    assert _origin(seeded, "domain:2")["name"] == "*.example.com"


@pytest.mark.parametrize("token", [
    "", "user", "user:", "user:0", "user:abc", "user:3x", "nope:3", "user:3/../../x",
    "https://evil.example", "user:99",  # the last one is well-formed but doesn't exist
])
def test_origin_is_null_for_an_invalid_unknown_or_deleted_origin(seeded, token):
    assert _origin(seeded, token) is None


def test_origin_needs_a_session(api_client):
    assert api_client.get("/api/v1/lookups/origin?from=user:3").status_code == 401


def test_entity_lookups_list_pickers_in_classic_order_and_labels(seeded):
    data = seeded.get("/api/v1/lookups/entities").get_json()
    assert data["users"] == [{"id": 3, "label": "Alex", "username": "alex"}]
    # An empty label falls back to the MAC, like the classic combobox.
    assert [d["label"] for d in data["devices"]] == ["aa:bb:cc:dd:ee:08", "Kitchen TV"]


def test_entity_lookups_never_send_password_hashes(seeded):
    assert "password" not in seeded.get("/api/v1/lookups/entities").get_data(as_text=True)


def test_time_zones_come_from_the_server(signed_in):
    zones = signed_in.get("/api/v1/lookups/time-zones").get_json()["items"]
    assert "America/New_York" in zones and zones == sorted(zones)
