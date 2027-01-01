"""common/client_refs.py: $client names to devices, people and groups, and the addresses each holds."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api_factories import make_device, make_group, make_user
from client_refs import ClientDirectory, ClientRefAddresses


def test_names_resolve_to_references_without_regard_to_case_or_spaces(conn):
    alex = make_user("alex", "Alex Smith")
    tvs = make_group("TVs")
    tablet = make_device("aa:bb:cc:dd:ee:01", label="Kids Tablet", user_id=alex)
    shared = make_device("aa:bb:cc:dd:ee:02", label="Phone")
    other = make_device("aa:bb:cc:dd:ee:03", label="phone")

    directory = ClientDirectory.load(conn)

    assert directory.refs(" kids tablet ") == (f"device:{tablet}",)
    assert directory.refs("PHONE") == (f"device:{shared}", f"device:{other}")    # a shared name names them all
    assert directory.refs("person:Alex Smith") == directory.refs("person:alex") == (f"person:{alex}",)
    assert directory.refs("group:tvs") == (f"group:{tvs}",)
    assert directory.refs("nobody") == directory.refs("person:nobody") == ()


def test_every_reference_holds_the_addresses_of_its_devices_dns_filtering_applies_to(conn):
    alex = make_user("alex", "Alex")
    tvs = make_group("TVs")
    tablet = make_device("aa:bb:cc:dd:ee:01", user_id=alex)
    tv = make_device("aa:bb:cc:dd:ee:02", group_id=tvs)
    away = make_device("aa:bb:cc:dd:ee:03")
    rows = [
        SimpleNamespace(id=tv, user_id=None, group_id=tvs, ipv4_address="192.168.1.40"),
        SimpleNamespace(id=tablet, user_id=alex, group_id=None, ipv4_address="192.168.1.11"),  # two bindings
        SimpleNamespace(id=tablet, user_id=alex, group_id=None, ipv4_address="192.168.1.10"),
        SimpleNamespace(id=None, user_id=None, group_id=None, ipv4_address="192.168.1.99"),  # an orphaned binding
    ]

    refs = ClientRefAddresses.load(conn, [vars(row) for row in rows]).to_json()

    assert refs == {
        f"device:{tablet}": ["192.168.1.10", "192.168.1.11"], f"device:{tv}": ["192.168.1.40"], f"device:{away}": [],
        f"group:{tvs}": ["192.168.1.40"], f"person:{alex}": ["192.168.1.10", "192.168.1.11"],
    }
    assert list(refs) == sorted(refs)


@pytest.mark.parametrize("address", ["fd00::1", "192.168.001.10", "not an address"])
def test_an_address_the_plugin_would_refuse_is_never_in_the_policy(address):
    with pytest.raises(ValueError):
        ClientRefAddresses({"device:1": [address]})

