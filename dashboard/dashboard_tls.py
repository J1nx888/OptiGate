"""Issues and maintains the dashboard's own HTTPS certificate.

The dashboard's plain-HTTP-only listener broke on phones whose browsers
upgrade every address to https:// (confirmed live 2026-09-24: an S25 sent
a TLS ClientHello to http://192.168.1.200:8787, waitress sat waiting for
an HTTP request that never came, and the browser gave up with
ERR_TIMED_OUT). It also sent the admin's Basic-auth password over Wi-Fi
in the clear. The fix is a TLS front (dashboard-tls/, HAProxy) that owns
port 8787 and serves HTTPS with the certificate this module writes.

The certificate is signed by the same OptiGate CA Squid uses, so any
device that already trusts that CA (every bump-enabled device must) gets
no warning. This module runs inside the dashboard, which already holds
the CA key (it can replace it from the Settings page), so the TLS front
only ever sees this one leaf certificate and its key -- never the CA key,
which can mint a trusted certificate for any site.

Every cycle re-checks the existing certificate and reissues it if it's
missing, wasn't issued by the current CA (an admin replaced the CA), is
within RENEW_BEFORE_DAYS of expiry, or doesn't cover exactly the names
the dashboard is reachable at (DASHBOARD_URL's host, the optigate.home
name, localhost, and the box's tunnel address while away from home is on). dashboard-tls reloads HAProxy when the file changes.

While the OptiGate app manages a phone, the certificate also keeps the
household names it carried before (internal #819): a phone asks for the box by
the name it knows, and learns a new one only from the box's answer.

Uses the openssl CLI, same as the dashboard's existing CA validation
(no extra Python dependency)."""
from __future__ import annotations

import ipaddress
import logging
import os
import secrets
import subprocess
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

import db
import tunnel

log = logging.getLogger("dashboard_tls")

DEFAULT_TLS_PATH = Path(os.environ.get("OG_DASHBOARD_TLS_PATH", "/tls/dashboard.pem"))
# 397 days: under the 398-day ceiling Apple and Chrome apply to server
# certificates, so no client rejects it for being too long-lived.
VALIDITY_DAYS = 397
RENEW_BEFORE_DAYS = 30
DEFAULT_INTERVAL_SECONDS = 300.0
# Until the first certificate exists: the proxy creates the CA a few seconds
# after both containers start, and nothing answers on 8787 until then.
FIRST_ISSUE_RETRY_SECONDS = 5.0


class DashboardTlsError(RuntimeError):
    pass


def desired_names(
    dashboard_url: str | None, hostname: str, tunnel_address: str | None = None,
) -> tuple[list[str], list[str]]:
    """Returns (dns_names, ip_addresses) the certificate must cover: the
    host in DASHBOARD_URL (the address setup.sh configures for LAN
    access), the optigate.home-style name, loopback for SSH
    port-forwarded access, and the box's tunnel address while away from
    home is on, where admin phones open the dashboard (internal #247)."""
    dns = {"localhost", hostname.lower()}
    ips = {"127.0.0.1"}
    if tunnel_address:
        ips.add(tunnel_address)
    host = urlparse(dashboard_url).hostname if dashboard_url else None
    if host:
        try:
            ips.add(str(ipaddress.ip_address(host)))
        except ValueError:
            dns.add(host.lower())
    return sorted(dns), sorted(ips)


def _san_value(dns: list[str], ips: list[str]) -> str:
    return ",".join([f"DNS:{d}" for d in dns] + [f"IP:{i}" for i in ips])


def _openssl(*args: str, input: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["openssl", *args], input=input, capture_output=True, timeout=30)


def _cert_names(pem_path: Path) -> tuple[list[str], list[str]] | None:
    result = _openssl("x509", "-noout", "-ext", "subjectAltName", "-in", str(pem_path))
    if result.returncode != 0:
        return None
    dns, ips = [], []
    for token in result.stdout.decode("utf-8", "replace").replace("\n", ",").split(","):
        token = token.strip()
        if token.startswith("DNS:"):
            dns.append(token[4:].lower())
        elif token.startswith("IP Address:"):
            ips.append(token[len("IP Address:"):])
    return sorted(dns), sorted(ips)


def reissue_reason(
    pem_path: Path, ca_cert_path: Path, dns: list[str], ips: list[str],
) -> str | None:
    """Why the certificate at `pem_path` needs reissuing, or None if it's
    still good."""
    if not pem_path.exists() or pem_path.stat().st_size == 0:
        return "no certificate yet"
    if _openssl("verify", "-CAfile", str(ca_cert_path), str(pem_path)).returncode != 0:
        return "not issued by the current CA"
    if _openssl("x509", "-noout", "-checkend", str(RENEW_BEFORE_DAYS * 86400), "-in", str(pem_path)).returncode != 0:
        return f"expires within {RENEW_BEFORE_DAYS} days"
    if _cert_names(pem_path) != (dns, ips):
        return "the names it covers changed"
    return None


def issue(
    pem_path: Path, ca_cert_path: Path, ca_key_path: Path, dns: list[str], ips: list[str],
) -> None:
    """Writes a fresh ECDSA P-256 key and a certificate for `dns`/`ips`
    signed by the CA, as one PEM (certificate, then key -- the layout
    HAProxy's `crt` expects), atomically and owner-readable only."""
    common_name = next((d for d in dns if d != "localhost"), "OptiGate dashboard")
    extensions = "\n".join([
        "basicConstraints=critical,CA:FALSE",
        "keyUsage=critical,digitalSignature",
        "extendedKeyUsage=serverAuth",
        f"subjectAltName={_san_value(dns, ips)}",
        "subjectKeyIdentifier=hash",
        "authorityKeyIdentifier=keyid,issuer",
    ]) + "\n"
    with tempfile.TemporaryDirectory() as tmp:
        key, csr, crt, ext = (Path(tmp) / n for n in ("leaf.key", "leaf.csr", "leaf.crt", "leaf.ext"))
        ext.write_text(extensions)
        steps = [
            ("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
             "-keyout", str(key), "-subj", f"/CN={common_name}", "-out", str(csr)),
            ("x509", "-req", "-in", str(csr), "-CA", str(ca_cert_path), "-CAkey", str(ca_key_path),
             "-set_serial", "0x" + secrets.token_hex(16), "-days", str(VALIDITY_DAYS), "-sha256",
             "-extfile", str(ext), "-out", str(crt)),
        ]
        for step in steps:
            result = _openssl(*step)
            if result.returncode != 0:
                raise DashboardTlsError(
                    f"openssl {step[0]} failed: {result.stderr.decode('utf-8', 'replace').strip()}"
                )
        pem_path.parent.mkdir(parents=True, exist_ok=True)
        staging = pem_path.with_name(pem_path.name + ".tmp")
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(crt.read_bytes() + key.read_bytes())
        os.replace(staging, pem_path)


def _former_names(conn, pem_path: Path) -> set[str]:
    """The household names on the certificate there is, while the app manages any phone."""
    if conn.execute("SELECT 1 FROM managed_devices LIMIT 1").fetchone() is None:
        return set()

    dns, _ips = _cert_names(pem_path) or ([], [])
    return {name for name in dns if name.endswith(db.OPTIGATE_HOSTNAME_SUFFIX)}


def ensure(
    conn, pem_path: Path, ca_cert_path: Path, ca_key_path: Path, dashboard_url: str | None,
) -> str | None:
    """Reissues the certificate if it needs it. Returns the reason it was
    reissued, or None if the existing one was still good."""
    if not ca_cert_path.exists() or not ca_key_path.exists():
        raise DashboardTlsError(f"the OptiGate CA isn't there yet ({ca_cert_path}) -- the proxy container creates it")
    network = tunnel.configured_range(conn)
    dns, ips = desired_names(
        dashboard_url, db.optigate_hostname(conn), str(tunnel.box_address(network)) if network else None,
    )
    dns = sorted({*dns, *_former_names(conn, pem_path)})
    reason = reissue_reason(pem_path, ca_cert_path, dns, ips)
    if reason:
        issue(pem_path, ca_cert_path, ca_key_path, dns, ips)
        log.info("dashboard HTTPS certificate issued (%s) for %s", reason, _san_value(dns, ips))
    return reason


def start(
    ca_cert_path: Path,
    ca_key_path: Path,
    pem_path: Path = DEFAULT_TLS_PATH,
    interval: float = DEFAULT_INTERVAL_SECONDS,
    stop_event: threading.Event | None = None,
    first_issue_retry: float = FIRST_ISSUE_RETRY_SECONDS,
) -> threading.Thread:
    """Runs ensure() immediately and then every `interval` seconds on a
    daemon thread (own DB connection, sqlite3 connections are
    single-thread). A failed cycle is logged and retried next cycle --
    the existing certificate, if any, keeps being served meanwhile. With
    no certificate yet, the next cycle comes after `first_issue_retry`."""
    stop = stop_event or threading.Event()

    def _loop() -> None:
        conn = None
        try:
            while True:
                try:
                    if conn is None:
                        conn = db.get_conn()
                    ensure(conn, pem_path, ca_cert_path, ca_key_path, os.environ.get("DASHBOARD_URL"))
                except DashboardTlsError as exc:
                    log.warning("dashboard HTTPS certificate not issued: %s -- retrying next cycle", exc)
                except Exception:
                    log.exception("dashboard HTTPS certificate check failed -- retrying next cycle")
                if stop.wait(interval if pem_path.exists() else min(interval, first_issue_retry)):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="dashboard-tls-cert", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread
