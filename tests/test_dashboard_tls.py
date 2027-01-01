"""dashboard/dashboard_tls.py: issuing and maintaining the dashboard's
HTTPS certificate. Runs the real openssl CLI (the module has no other
implementation to fake) against a throwaway CA per test."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading

import db
import pytest

import dashboard_tls

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI")

DASHBOARD_URL = "http://192.168.1.200:8787"


def _make_ca(directory, name="Test CA"):
    directory.mkdir(parents=True, exist_ok=True)
    cert, key = directory / "ca_cert.pem", directory / "ca_key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "3650", "-subj", f"/CN={name}",
         "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign"],
        check=True, capture_output=True,
    )
    return cert, key


def _x509(pem, *args):
    return subprocess.run(
        ["openssl", "x509", "-noout", "-in", str(pem), *args], check=True, capture_output=True, text=True,
    ).stdout


@pytest.fixture
def ca(tmp_path):
    return _make_ca(tmp_path / "ca")


@pytest.fixture
def pem(tmp_path):
    return tmp_path / "tls" / "dashboard.pem"


def test_desired_names_cover_the_dashboard_url_ip_the_hostname_and_loopback():
    dns, ips = dashboard_tls.desired_names(DASHBOARD_URL, "optigate.home")
    assert dns == ["localhost", "optigate.home"]
    assert ips == ["127.0.0.1", "192.168.1.200"]


def test_desired_names_treat_a_named_dashboard_url_host_as_a_dns_name():
    dns, ips = dashboard_tls.desired_names("https://Dash.Example.Lan:8787", "optigate.home")
    assert dns == ["dash.example.lan", "localhost", "optigate.home"]
    assert ips == ["127.0.0.1"]


def test_desired_names_without_a_dashboard_url():
    assert dashboard_tls.desired_names(None, "optigate.home") == (["localhost", "optigate.home"], ["127.0.0.1"])


def _manage_a_phone(conn) -> int:
    device = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:01', ?)",
                          (db.now_iso(),)).lastrowid
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at) "
        "VALUES (?, 'key', '1.0.0', ?)", (device, db.now_iso()),
    )
    return device


def _rename(conn, prefix: str) -> None:
    db.set_setting(conn, "optigate_hostname_prefix", prefix)


def _names(pem) -> list[str]:
    return dashboard_tls._cert_names(pem)[0]


def test_a_former_name_stays_while_a_phone_is_managed(conn, ca, pem):
    _manage_a_phone(conn)
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)

    for prefix in ("family", "house"):
        _rename(conn, prefix)
        assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) == "the names it covers changed"

    assert _names(pem) == ["family.home", "house.home", "localhost", "optigate.home"]
    assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) is None


def test_a_former_name_goes_once_no_phone_is_managed(conn, ca, pem):
    device = _manage_a_phone(conn)
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    _rename(conn, "family")
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)

    conn.execute("DELETE FROM managed_devices WHERE device_id = ?", (device,))
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)

    assert _names(pem) == ["family.home", "localhost"]


def test_ensure_issues_a_server_certificate_signed_by_the_ca(conn, ca, pem):
    ca_cert, ca_key = ca

    reason = dashboard_tls.ensure(conn, pem, ca_cert, ca_key, DASHBOARD_URL)

    assert reason == "no certificate yet"
    text = _x509(pem, "-text")
    assert "DNS:localhost" in text and "DNS:optigate.home" in text
    assert "IP Address:127.0.0.1" in text and "IP Address:192.168.1.200" in text
    assert "TLS Web Server Authentication" in text
    assert "CA:FALSE" in text
    assert subprocess.run(
        ["openssl", "verify", "-CAfile", str(ca_cert), "-purpose", "sslserver", str(pem)], capture_output=True,
    ).returncode == 0
    # One file holding the certificate and then its key, the layout
    # HAProxy's `crt` expects.
    body = pem.read_text()
    assert body.index("BEGIN CERTIFICATE") < body.index("PRIVATE KEY")
    assert not pem.with_name(pem.name + ".tmp").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_issued_file_is_owner_readable_only(conn, ca, pem):
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    assert pem.stat().st_mode & 0o777 == 0o600


def test_ensure_leaves_a_current_certificate_alone(conn, ca, pem):
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    before = pem.read_bytes()

    assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) is None
    assert pem.read_bytes() == before


def test_ensure_reissues_when_the_dashboard_address_changes(conn, ca, pem):
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)

    reason = dashboard_tls.ensure(conn, pem, *ca, "http://192.168.1.251:8787")

    assert reason == "the names it covers changed"
    assert "IP Address:192.168.1.251" in _x509(pem, "-ext", "subjectAltName")


def test_ensure_reissues_when_the_hostname_prefix_changes(conn, ca, pem):
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    db.set_setting(conn, "optigate_hostname_prefix", "family")

    assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) == "the names it covers changed"
    assert "DNS:family.home" in _x509(pem, "-ext", "subjectAltName")


def test_ensure_reissues_after_the_ca_is_replaced(conn, tmp_path, ca, pem):
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    new_cert, new_key = _make_ca(tmp_path / "new_ca", name="Replacement CA")

    assert dashboard_tls.ensure(conn, pem, new_cert, new_key, DASHBOARD_URL) == "not issued by the current CA"
    assert "Replacement CA" in _x509(pem, "-issuer")


def test_ensure_reissues_a_certificate_close_to_expiry(conn, ca, pem, monkeypatch):
    monkeypatch.setattr(dashboard_tls, "VALIDITY_DAYS", dashboard_tls.RENEW_BEFORE_DAYS - 1)
    dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL)
    monkeypatch.undo()

    assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) == f"expires within {dashboard_tls.RENEW_BEFORE_DAYS} days"


def test_ensure_reissues_a_garbled_file(conn, ca, pem):
    pem.parent.mkdir(parents=True)
    pem.write_text("not a certificate")

    assert dashboard_tls.ensure(conn, pem, *ca, DASHBOARD_URL) == "not issued by the current CA"
    assert "BEGIN CERTIFICATE" in pem.read_text()


def test_ensure_raises_when_the_ca_does_not_exist_yet(conn, tmp_path, pem):
    with pytest.raises(dashboard_tls.DashboardTlsError):
        dashboard_tls.ensure(conn, pem, tmp_path / "missing.pem", tmp_path / "missing.key", DASHBOARD_URL)
    assert not pem.exists()


def test_start_issues_immediately_and_survives_a_failing_cycle(conn, tmp_path, pem, monkeypatch, wait_until):
    ca_dir = tmp_path / "late_ca"
    ca_cert, ca_key = ca_dir / "ca_cert.pem", ca_dir / "ca_key.pem"
    monkeypatch.setenv("DASHBOARD_URL", DASHBOARD_URL)

    stop = threading.Event()
    thread = dashboard_tls.start(ca_cert, ca_key, pem, interval=0.05, stop_event=stop)
    try:
        # The CA doesn't exist on the first cycles (proxy not up yet);
        # the loop must keep going and issue once it appears.
        _make_ca(ca_dir)
        assert wait_until(lambda: pem.exists() and pem.stat().st_size > 0)
    finally:
        stop.set()
        thread.join(timeout=2.0)
    assert not thread.is_alive()


def test_a_first_install_issues_soon_after_the_ca_appears_not_a_full_interval_later(
        conn, tmp_path, pem, monkeypatch, wait_until):
    """The proxy makes the CA after the dashboard starts; waiting the
    5-minute interval outlasted setup.sh's 2-minute check (2026-12-03)."""
    ca_dir = tmp_path / "late_ca"
    ca_cert, ca_key = ca_dir / "ca_cert.pem", ca_dir / "ca_key.pem"
    monkeypatch.setenv("DASHBOARD_URL", DASHBOARD_URL)

    stop = threading.Event()
    thread = dashboard_tls.start(ca_cert, ca_key, pem, interval=3600, stop_event=stop, first_issue_retry=0.05)
    try:
        _make_ca(ca_dir)
        assert wait_until(lambda: pem.exists() and pem.stat().st_size > 0)
    finally:
        stop.set()
        thread.join(timeout=2.0)
    assert not thread.is_alive()


def test_the_tunnel_address_is_covered_while_away_from_home_is_on():
    """Admin phones open https://10.214.0.1:8787 (internal #247)."""
    assert dashboard_tls.desired_names(None, "optigate.home", "10.214.0.1") == (
        ["localhost", "optigate.home"], ["10.214.0.1", "127.0.0.1"])
