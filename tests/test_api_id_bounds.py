"""Ids past what SQLite can store are refused like any other bad id, never a server error."""
from __future__ import annotations

import pytest

LARGEST_ID = 2**63 - 1


@pytest.mark.parametrize("item_id", [LARGEST_ID, LARGEST_ID + 1, 10**30], ids=["largest", "one-past", "huge"])
def test_an_id_in_the_address_that_nothing_has_is_not_found(signed_in, item_id):
    assert signed_in.get(f"/api/v1/devices/{item_id}").status_code == 404


def test_an_id_in_a_list_past_the_largest_is_refused(signed_in):
    response = signed_in.post("/api/v1/devices/bulk-delete", json={"ids": [LARGEST_ID + 1]})

    assert response.status_code == 400
    assert response.get_json()["error"]["field"] == "ids"


def test_a_number_past_the_largest_is_refused(signed_in):
    response = signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [1], "group_id": LARGEST_ID + 1})

    assert response.status_code == 400
    assert response.get_json()["error"]["field"] == "group_id"
