"""The box's name and home address a managed phone is told
(dashboard/services/box_location.py, internal #819)."""
from __future__ import annotations

import os
import shutil
import time

import pytest

import dashboard_tls
import db
from services.box_location import BoxLocation, ServedCertificate
from test_dashboard_tls import DASHBOARD_URL, _make_ca, _manage_a_phone, _rename

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI")


@pytest.fixture
def ca(tmp_path):
    return _make_ca(tmp_path / "ca")


@pytest.fixture
def pem(tmp_path):
    return tmp_path / "tls" / "dashboard.pem"


def _issue(conn, ca, pem, age_seconds: int = 600) -> None:
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    issued = time.time() - age_seconds
    os.utime(pem, (issued, issued))


def _told(conn, pem, url: str = DASHBOARD_URL) -> dict | None:
    return BoxLocation(conn, url, ServedCertificate(pem)).policy()["box"]


def test_a_phone_is_told_the_name_and_the_home_address(conn, ca, pem):
    _issue(conn, ca, pem)

    assert _told(conn, pem) == {"host": "optigate.home", "address": "192.168.1.200"}


def test_a_new_name_is_told_only_once_the_box_answers_to_it(conn, ca, pem):
    _manage_a_phone(conn)
    _issue(conn, ca, pem)
    _rename(conn, "family")
    assert _told(conn, pem) is None

    _issue(conn, ca, pem, age_seconds=30)
    assert _told(conn, pem) is None

    _issue(conn, ca, pem)
    assert _told(conn, pem) == {"host": "family.home", "address": "192.168.1.200"}


@pytest.mark.parametrize("url", ["", "https://dash.example.lan:8787"])
def test_without_a_home_address_nothing_is_told(conn, ca, pem, url):
    _issue(conn, ca, pem)

    assert _told(conn, pem, url) is None


def test_without_a_readable_certificate_nothing_is_told(conn, pem):
    assert _told(conn, pem) is None

    pem.parent.mkdir()
    pem.write_text("not a certificate")
    os.utime(pem, (1, 1))
    assert _told(conn, pem) is None
