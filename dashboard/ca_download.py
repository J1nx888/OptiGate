"""The CA certificate as a device downloads it (internal #209).

A device must install it before it can trust any OptiGate HTTPS page, so
it is offered over plain HTTP at http://optigate.home/ca-cert (port 80,
block_page_server.py) as well as by the dashboard app. It is public: the
same certificate is presented to every device whose traffic is decrypted.
"""
from __future__ import annotations

import os
from pathlib import Path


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
            return self._file.read_bytes()
        except OSError:
            return None
