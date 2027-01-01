"""Which name and home address a managed phone asks for the box by (GH
#819), sent with every check-in: the two its enrolment code gave, which
would otherwise be wrong for good once either changes."""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

import db
from dashboard_tls import DEFAULT_TLS_PATH
from optigate_rewrite import parse_block_page_ip

# dashboard-tls looks for a new certificate every minute (entrypoint.sh).
_RELOADED_AFTER_SECONDS = 120


class ServedCertificate:
    """The certificate the box's fronts show."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or DEFAULT_TLS_PATH

    def names(self, host: str) -> bool:
        """Whether a phone asking for `host` gets an answer: the certificate carries the name, and the fronts
        have had time to load it."""
        from cryptography import x509

        try:
            if time.time() - self._path.stat().st_mtime < _RELOADED_AFTER_SECONDS:
                return False
            certificate = x509.load_pem_x509_certificate(self._path.read_bytes())
            names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        except (OSError, ValueError, x509.ExtensionNotFound):
            return False

        return host in names.get_values_for_type(x509.DNSName)


class BoxLocation:
    def __init__(self, conn: sqlite3.Connection, dashboard_url: str | None = None,
                 certificate: ServedCertificate | None = None) -> None:
        self._conn = conn
        self._dashboard_url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url
        self._certificate = certificate or ServedCertificate()

    def policy(self) -> dict:
        """None while either isn't known to work: the phone keeps what it has. An app before this reads none of it."""
        host = db.optigate_hostname(self._conn)
        address = parse_block_page_ip(self._dashboard_url)
        if not address or not self._certificate.names(host):
            return {"box": None}

        return {"box": {"host": host, "address": address}}
