"""common/dns_local_names.py: what a local DNS name and its answer may be, and the policy.json entry a row
becomes."""
from __future__ import annotations

import pytest

from dns_local_names import LocalName


@pytest.mark.parametrize("name", ["printer.home", "nas.lab.home", "*.lab.home", "files.example.com", "a-1.b2.home"])
def test_accepted_names(name):
    assert LocalName.is_name(name)


@pytest.mark.parametrize("name", [
    "printer", "*.home", "*.*.lab.home", "lab.*.home", "Printer.home", "printer.home.", "-printer.home",
    "printer_1.home", "a..home", "1.2.3.4", "", "x" * 64 + ".home",
])
def test_refused_names(name):
    assert not LocalName.is_name(name)


def test_an_address_becomes_an_a_entry_and_a_host_a_cname():
    assert LocalName("printer.home", "192.168.1.50").to_policy() == {"name": "printer.home", "a": "192.168.1.50"}
    assert LocalName("*.lab.home", "nas.home").to_policy() == {"name": "*.lab.home", "cname": "nas.home"}


@pytest.mark.parametrize("answer", ["fd00::50", "192.168.001.050", "999.1.1.1", "http://nas.home", "nas", ""])
def test_refused_answers(answer):
    with pytest.raises(ValueError):
        LocalName("printer.home", answer)


@pytest.mark.parametrize(("name", "answer", "loops"), [
    ("nas.home", "nas.home", True),
    ("*.lab.home", "x.lab.home", True),
    ("*.lab.home", "lab.home", False),
    ("nas.home", "192.168.1.60", False),
])
def test_an_alias_to_itself_is_a_loop(name, answer, loops):
    assert LocalName(name, answer).is_self_alias() is loops


def test_a_refused_name_raises():
    with pytest.raises(ValueError):
        LocalName("printer", "192.168.1.50")
