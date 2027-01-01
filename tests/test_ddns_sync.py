"""When the box checks its public address and updates the endpoint's name
(controller/ddns_sync.py, internal #214)."""
from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta, timezone

import pytest

import db
import stored_secrets
import tunnel
from ddns import TOKEN_SETTING, DdnsError, DdnsStatus
from ddns_sync import CHECK_EVERY, REFRESH_EVERY, DynamicDns

_START = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
_TOKEN = "example-desec-token-0001"


class _Client:
    """Stands in for DesecClient: a public address, and the updates made."""

    def __init__(self) -> None:
        self.address = "203.0.113.7"
        self.fail_check = False
        self.fail_update = False
        self.checks = 0
        self.updates = []

    def public_address(self):
        self.checks += 1
        if self.fail_check:
            raise DdnsError("the address check failed: timed out")
        return ipaddress.ip_address(self.address)

    def update(self, name, address):
        if self.fail_update:
            raise DdnsError("deSEC refused the token")
        self.updates.append((name, str(address)))


class _Clock:
    def __init__(self) -> None:
        self.now = _START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def box(conn):
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    db.set_setting(conn, tunnel.ENDPOINT_SETTING, "home.example.net:51820")
    stored_secrets.set_secret(conn, TOKEN_SETTING, _TOKEN)
    client = _Client()
    clock = _Clock()
    return conn, client, clock, DynamicDns(client_for=lambda token: client, clock=clock)


def test_the_first_cycle_points_the_name_at_the_public_address(box):
    conn, client, clock, ddns = box

    ddns.sync(conn)

    assert client.updates == [("home.example.net", "203.0.113.7")]
    status = DdnsStatus.load(conn)
    assert (status.name, status.address, status.error) == ("home.example.net", "203.0.113.7", "")


def test_the_address_is_checked_only_every_few_minutes(box):
    conn, client, clock, ddns = box
    ddns.sync(conn)

    clock.now += CHECK_EVERY - timedelta(seconds=1)
    ddns.sync(conn)
    assert client.checks == 1

    clock.now += timedelta(seconds=2)
    ddns.sync(conn)
    assert client.checks == 2
    assert len(client.updates) == 1


def test_a_new_address_updates_the_name(box):
    conn, client, clock, ddns = box
    ddns.sync(conn)

    client.address = "198.51.100.4"
    clock.now += CHECK_EVERY + timedelta(seconds=1)
    ddns.sync(conn)

    assert client.updates[-1] == ("home.example.net", "198.51.100.4")


def test_an_unchanged_address_is_sent_again_once_a_day(box):
    conn, client, clock, ddns = box
    ddns.sync(conn)

    clock.now += REFRESH_EVERY + timedelta(seconds=1)
    ddns.sync(conn)

    assert len(client.updates) == 2


def test_a_new_endpoint_name_is_updated_at_once(box):
    conn, client, clock, ddns = box
    ddns.sync(conn)

    db.set_setting(conn, tunnel.ENDPOINT_SETTING, "away.example.net:51820")
    ddns.sync(conn)

    assert client.updates[-1] == ("away.example.net", "203.0.113.7")


def test_a_failure_is_recorded_raised_and_tried_again_later(box):
    conn, client, clock, ddns = box
    client.fail_update = True

    with pytest.raises(DdnsError):
        ddns.sync(conn)
    assert DdnsStatus.load(conn).error == "deSEC refused the token"

    ddns.sync(conn)
    assert client.checks == 1

    client.fail_update = False
    clock.now += CHECK_EVERY + timedelta(seconds=1)
    ddns.sync(conn)
    assert client.updates == [("home.example.net", "203.0.113.7")]
    assert DdnsStatus.load(conn).error == ""


def test_a_failed_check_keeps_the_last_address(box):
    conn, client, clock, ddns = box
    ddns.sync(conn)
    client.fail_check = True
    clock.now += CHECK_EVERY + timedelta(seconds=1)

    with pytest.raises(DdnsError):
        ddns.sync(conn)

    status = DdnsStatus.load(conn)
    assert status.address == "203.0.113.7"
    assert "timed out" in status.error


@pytest.mark.parametrize("change", ["feature_off", "no_token", "address_endpoint"])
def test_nothing_is_checked_without_a_name_and_a_token(box, change):
    conn, client, clock, ddns = box
    if change == "feature_off":
        db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    elif change == "no_token":
        stored_secrets.set_secret(conn, TOKEN_SETTING, "")
    else:
        db.set_setting(conn, tunnel.ENDPOINT_SETTING, "203.0.113.7:51820")

    ddns.sync(conn)

    assert client.checks == 0
