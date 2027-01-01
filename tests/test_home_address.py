"""The endpoint follows the home connection's address
(controller/home_address.py), and phones hear where the box is
(dashboard/services/phone_endpoints.py)."""
from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta, timezone

import pytest

import db
import tunnel
from ddns import DdnsError
from home_address import ADDRESS_CHANGED, CHECK_EVERY, EVENT_SOURCE, HomeAddress
from home_address_status import STATUS_SETTING, HomeAddressStatus
from services.phone_endpoints import PhoneEndpoints

_OLD = "203.0.113.7"
_NEW = "203.0.113.99"
_LATER = CHECK_EVERY + timedelta(seconds=1)


class _Check:
    """Stands in for AddressCheck."""

    def __init__(self) -> None:
        self.address = _OLD
        self.fail = False
        self.checks = 0

    def public_address(self):
        self.checks += 1
        if self.fail:
            raise DdnsError("the address check failed: timed out")
        return ipaddress.ip_address(self.address)


class _Parents:
    """Stands in for ParentAlert."""

    def __init__(self) -> None:
        self.delivers = True
        self.tried = []

    def send(self, conn, message: str) -> bool:
        self.tried.append(message)
        return self.delivers


class _Home:
    """The follower with its clock; check() is one check after the last."""

    def __init__(self, conn) -> None:
        self.conn = conn
        self.check_service = _Check()
        self.parents = _Parents()
        self.now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        self.follower = HomeAddress(self.check_service, self.parents, clock=lambda: self.now)

    def check(self, address: str | None = None) -> None:
        if address is not None:
            self.check_service.address = address
        self.now += _LATER
        self.follower.sync(self.conn)

    def endpoint(self) -> str | None:
        return tunnel.endpoint(self.conn)

    def events(self) -> list[str]:
        rows = self.conn.execute("SELECT message FROM system_events WHERE source = ?", (EVENT_SOURCE,)).fetchall()
        return [row["message"] for row in rows]


@pytest.fixture()
def home(conn):
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    db.set_setting(conn, tunnel.ENDPOINT_SETTING, f"{_OLD}:51999")
    return _Home(conn)


def test_a_changed_address_is_followed_once_seen_twice(home):
    home.check()
    home.check(_NEW)
    assert home.endpoint() == f"{_OLD}:51999"

    home.check()

    assert home.endpoint() == f"{_NEW}:51999"
    assert home.parents.tried == [ADDRESS_CHANGED]
    assert len(home.events()) == 1 and _NEW in home.events()[0] and _OLD in home.events()[0]

    home.check()
    assert home.parents.tried == [ADDRESS_CHANGED] and len(home.events()) == 1


def test_one_odd_answer_changes_nothing(home):
    home.check()
    home.check(_NEW)
    home.check(_OLD)
    home.check(_NEW)

    assert home.endpoint() == f"{_OLD}:51999"


def test_two_different_odd_answers_change_nothing(home):
    home.check()
    home.check(_NEW)
    home.check("203.0.113.50")

    assert home.endpoint() == f"{_OLD}:51999"


def test_an_endpoint_that_never_was_the_homes_address_is_left_alone(home):
    for _ in range(4):
        home.check(_NEW)

    assert home.endpoint() == f"{_OLD}:51999"
    assert home.parents.tried == []


def test_a_parents_new_endpoint_isnt_taken_back(home):
    home.check()
    db.set_setting(home.conn, tunnel.ENDPOINT_SETTING, "198.51.100.4:51820")

    for _ in range(3):
        home.check()

    assert home.endpoint() == "198.51.100.4:51820"


def test_an_endpoint_a_parent_changes_during_the_check_is_kept(home):
    home.check()
    home.check(_NEW)
    answer = home.check_service.public_address

    def changed_meanwhile():
        db.set_setting(home.conn, tunnel.ENDPOINT_SETTING, "home.example.net:51820")
        return answer()

    home.check_service.public_address = changed_meanwhile
    home.check()

    assert home.endpoint() == "home.example.net:51820"
    assert home.parents.tried == [] and home.events() == []


def test_an_undelivered_alert_is_tried_again(home):
    home.parents.delivers = False
    home.check()
    home.check(_NEW)
    home.check()
    assert HomeAddressStatus.load(home.conn).alert_due

    home.parents.delivers = True
    home.check()
    home.check()

    assert home.parents.tried == [ADDRESS_CHANGED] * 2
    assert not HomeAddressStatus.load(home.conn).alert_due


def test_the_service_is_asked_only_every_few_minutes_even_when_it_fails(home):
    home.check_service.fail = True
    with pytest.raises(DdnsError):
        home.check()

    home.now += timedelta(seconds=60)
    home.follower.sync(home.conn)

    assert home.check_service.checks == 1


@pytest.mark.parametrize("enabled, endpoint", [
    ("0", f"{_OLD}:51820"),
    ("1", ""),
    ("1", "home.example.net:51820"),
])
def test_nothing_is_asked_without_an_address_to_follow(home, enabled, endpoint):
    db.set_setting(home.conn, tunnel.ENABLED_SETTING, enabled)
    db.set_setting(home.conn, tunnel.ENDPOINT_SETTING, endpoint)

    home.check()

    assert home.check_service.checks == 0


@pytest.mark.parametrize("stored", ["", "not json", "[]", "7"])
def test_a_damaged_status_reads_as_never_checked(home, stored):
    db.set_setting(home.conn, STATUS_SETTING, stored)

    assert HomeAddressStatus.load(home.conn) == HomeAddressStatus()


def test_phones_hear_the_public_address_then_the_home_one(home):
    endpoints = PhoneEndpoints(home.conn, "https://192.168.1.200:8787", "51900")

    assert endpoints.policy() == {"endpoints": [f"{_OLD}:51999", "192.168.1.200:51900"]}


def test_without_a_known_home_address_phones_hear_the_public_one(home):
    assert PhoneEndpoints(home.conn, "", "").policy() == {"endpoints": [f"{_OLD}:51999"]}


def test_the_home_port_is_the_tunnels_default_when_unset(home):
    assert PhoneEndpoints(home.conn, "https://192.168.1.200:8787", "").policy()["endpoints"][1] == "192.168.1.200:51820"
