"""The CA certificate as a device downloads it (internal #209).

A device must install it before it can trust any OptiGate HTTPS page, so
it is offered over plain HTTP at http://optigate.home/ca-cert (port 80,
block_page_server.py) as well as by the dashboard app. It is public: the
same certificate is presented to every device whose traffic is decrypted.

Security: the file may hold more than the certificate, its private key
even, when an admin put in a combined file (internal #819). Only what
PublicCertificate finds in it leaves the box.
"""
from __future__ import annotations

import os
import re
from pathlib import Path


class PublicCertificate:
    """What may be published of a certificate file: its certificate blocks, as PEM text."""

    # Base64 only between the markers, so nothing else can hide in a block.
    _BLOCK = re.compile(rb"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----\r?\n?")
    # Every kind of private key: PRIVATE KEY, RSA PRIVATE KEY, ENCRYPTED PRIVATE KEY, ...
    _PRIVATE_KEY = b"PRIVATE KEY-----"

    def __init__(self, content: bytes) -> None:
        self._content = content

    def pem(self) -> bytes | None:
        """The certificates in the file's order; None when it has none. A binary (DER) certificate is
        converted: Squid and the app read only PEM."""
        blocks = self._BLOCK.findall(self._content)
        if blocks:
            return b"".join(block if block.endswith(b"\n") else block + b"\n" for block in blocks)

        return self._from_der()

    def holds_private_key(self) -> bool:
        return self._PRIVATE_KEY in self._content

    def _from_der(self) -> bytes | None:
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding

        try:
            return x509.load_der_x509_certificate(self._content).public_bytes(Encoding.PEM)
        except ValueError:
            return None


class CaDownload:
    PATH = "/ca-cert"
    CONTENT_TYPE = "application/x-x509-ca-cert"
    FILENAME = "optigate-ca.crt"
    MISSING = (
        "The CA certificate hasn't been generated yet. Start the proxy "
        "container first, then reload this page."
    )

    def __init__(self, file: Path | None = None) -> None:
        self._file = file or Path(os.environ.get("OG_CA_CERT_PATH", "/config/ssl_cert/ca_cert.pem"))

    @property
    def file(self) -> Path:
        return self._file

    def body(self) -> bytes | None:
        """The certificate, or None before the proxy has generated it."""
        try:
            return PublicCertificate(self._file.read_bytes()).pem()
        except OSError:
            return None
