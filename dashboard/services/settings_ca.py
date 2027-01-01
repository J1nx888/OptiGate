"""The SSL-Bump CA: the certificate and private key Squid mints per-site certificates from.

Security: the private key is never returned to a caller; it is written readable by its owner only. The
certificate file is published (dashboard/ca_download.py), so only certificates are stored in it (internal #819)."""
from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path

import system_events
from ca_download import PublicCertificate
from services.result import Notice, ServiceError, chain

log = logging.getLogger("dashboard")

CA_CERT_RESTART_NOTICE = (
    "Restart the proxy container (docker compose restart proxy) for Squid to actually use it -- "
    "unlike everything else in this dashboard, cert=/key= is only read at Squid startup, not live. "
    "Every device also needs the new certificate re-trusted; the old one no longer matches."
)
# Real CA certs/keys are a few KB -- a generous cap against picking a huge
# file, without needing a streaming read for what is always a tiny upload.
CA_UPLOAD_MAX_BYTES = 64_000
CA_SUBJECT_MAX_LENGTH = 200
# What proxy/entrypoint.sh uses on first run.
CA_KEY = "rsa:2048"
CA_VALID_DAYS = 3650
PRIVATE_FILE_MODE = 0o600
BACKUP_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
# openssl -subj's field separator, its multi-value separator, its escape,
# and control characters: each would let a typed value add subject fields.
CA_SUBJECT_UNSAFE = re.compile(r"[/+\\\x00-\x1f\x7f]")
# The two extensions Squid needs, as `openssl x509 -ext` names them.
BASIC_CONSTRAINTS = "X509v3 Basic Constraints"
KEY_USAGE = "X509v3 Key Usage"
OPENSSL_TIMEOUT_SECONDS = 30


def _openssl(args: list[str], given: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["openssl", *args], input=given, capture_output=True, timeout=OPENSSL_TIMEOUT_SECONDS)


@dataclass(frozen=True)
class CaPaths:
    cert: Path
    key: Path


class PrivateFile:
    """A file readable by its owner only, from the moment it exists: created 0600 in a temp file, then
    renamed into place (internal #108)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def write(self, data: bytes) -> None:
        os.replace(self.stage(data), self._path)

    def stage(self, data: bytes) -> Path:
        """`data` in a 0600 temp file next to this one, for the caller to rename into place."""
        tmp = self._path.with_name(self._path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PRIVATE_FILE_MODE)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            os.chmod(tmp, PRIVATE_FILE_MODE)  # in case the tmp file already existed with a wider mode
        except OSError:
            pass  # e.g. Windows in local dev
        return tmp


class CaPair:
    """A CA certificate and private key, checked before anything is written: Squid itself reads
    cert=/key= with no validation, so a bad pair would fail every bump-mode site silently.

    Of the certificate file it keeps only the certificates; one with none is kept as given, for problem()
    to refuse."""

    _PEM_MARK = b"-----BEGIN "

    def __init__(self, cert_file: bytes, key_pem: bytes) -> None:
        certificate = PublicCertificate(cert_file)
        published = certificate.pem()
        self.cert_pem = cert_file if published is None else published
        self.key_pem = key_pem
        self.key_was_with_certificate = certificate.holds_private_key()
        self._has_certificate = published is not None

    def problem(self) -> tuple[str, str] | None:
        """(code, reason) if the pair can't be used for Squid's ssl-bump, else None."""
        extensions = self._extensions() if self._has_certificate else None
        if extensions is None:
            return "settings.ca.not_x509", "That doesn't look like a valid X.509 certificate."

        # The two extensions proxy/entrypoint.sh sets on the default CA --
        # without them Squid can't mint per-site certificates from this key.
        if "CA:TRUE" not in extensions.get(BASIC_CONSTRAINTS, ()):
            return ("settings.ca.not_ca", 'This isn\'t a CA certificate (missing "basicConstraints CA:TRUE") -- '
                    "Squid can't mint per-site certificates from it.")
        if "Certificate Sign" not in extensions.get(KEY_USAGE, ()):
            return ("settings.ca.no_cert_sign", "This certificate's key usage doesn't allow certificate signing "
                    '("keyCertSign") -- Squid can\'t mint per-site certificates from it.')

        key_check = _openssl(["pkey", "-noout"], self.key_pem)
        if key_check.returncode != 0:
            return ("settings.ca.bad_key", "That doesn't look like a valid private key (or it's encrypted/"
                    "password-protected -- Squid needs an unencrypted key).")
        if self._PEM_MARK not in self.key_pem:
            return ("settings.ca.key_not_pem", "That private key is in the binary DER format, which Squid can't "
                    'read. Convert it to PEM (text that starts with "-----BEGIN") and pick that file.')

        cert_pubkey = self._public_key_der(self.cert_pem, from_cert=True)
        key_pubkey = self._public_key_der(self.key_pem, from_cert=False)
        if cert_pubkey is None or key_pubkey is None or cert_pubkey != key_pubkey:
            return "settings.ca.mismatch", "The certificate and private key don't match each other."
        return None

    def _extensions(self) -> dict[str, tuple[str, ...]] | None:
        """The certificate's basic constraints and key usage, each as its values; None if it isn't a
        certificate. Read by extension, not from -text, so a subject containing "CA:TRUE" can't pass."""
        check = _openssl(["x509", "-noout", "-ext", "basicConstraints,keyUsage"], self.cert_pem)
        if check.returncode != 0:
            return None

        extensions: dict[str, tuple[str, ...]] = {}
        name = None
        for line in check.stdout.decode("utf-8", "replace").splitlines():
            if line[:1].isspace() and name:
                extensions[name] += tuple(value.strip() for value in line.split(","))
            elif ":" in line:
                name = line.split(":", 1)[0].strip()
                extensions[name] = ()
        return extensions

    @staticmethod
    def _public_key_der(pem_bytes: bytes, *, from_cert: bool) -> bytes | None:
        """DER public key from a cert or a private key, whatever the key algorithm (RSA, EC, ...). None if
        openssl can't extract one."""
        extract = _openssl(["x509", "-noout", "-pubkey"] if from_cert else ["pkey", "-pubout"], pem_bytes)
        if extract.returncode != 0:
            return None
        der = _openssl(["pkey", "-pubin", "-outform", "DER"], extract.stdout)
        return der.stdout if der.returncode == 0 else None


class CaAudit:
    """Events rows for refused CA changes."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def refused(self, *, client_ip: str) -> None:
        system_events.log_event(self._conn, "settings", "error",
                                f"CA certificate change refused: wrong admin password from {client_ip}.")
        self._conn.commit()

    def key_was_published(self) -> None:
        system_events.log_event(
            self._conn, "settings", "error",
            "The CA certificate file also held a private key, and anyone on the home network could download "
            "it. OptiGate has taken the key out of that file. Make a new CA certificate under Settings > Security: "
            "whoever has the old key can read what the devices that trust it send. First remove management on each "
            "phone the OptiGate app manages, because they stop checking in with a new certificate, and set them up "
            "again after it.")
        self._conn.commit()


class CaStore:
    """The CA certificate and key files Squid loads."""

    def __init__(self, paths: CaPaths) -> None:
        self._paths = paths

    def info(self) -> dict | None:
        """Subject/expiry/fingerprint of the current certificate. Parsed fresh with openssl every time (no
        new Python crypto dependency, and it always reflects the file Squid will actually load). None if the
        file doesn't exist yet or openssl can't parse it."""
        cert = self._paths.cert
        if not cert.exists():
            return None
        try:
            cert_pem = cert.read_bytes()
        except OSError:
            return None
        result = _openssl(["x509", "-noout", "-subject", "-enddate", "-fingerprint", "-sha256"], cert_pem)
        if result.returncode != 0:
            return None

        info: dict[str, str] = {}
        for line in result.stdout.decode("utf-8", "replace").splitlines():
            # Case-insensitive "Fingerprint=": openssl 3.5 prints "sha256
            # Fingerprint=", not "SHA256 Fingerprint=".
            if line.startswith("subject="):
                info["subject"] = line[len("subject="):].strip()
            elif line.startswith("notAfter="):
                info["expires"] = line[len("notAfter="):].strip()
            elif "fingerprint=" in line.lower():
                info["fingerprint"] = line.partition("=")[2].strip()
        return info or None

    def current(self) -> CaPair | None:
        """The installed pair; None unless both files exist."""
        if not (self._paths.cert.exists() and self._paths.key.exists()):
            return None
        return CaPair(self._paths.cert.read_bytes(), self._paths.key.read_bytes())

    def holds(self, pair: CaPair) -> bool:
        current = self.current()
        return current is not None and (current.cert_pem, current.key_pem) == (pair.cert_pem, pair.key_pem)

    def replace(self, pair: CaPair) -> None:
        """Backs up the current pair (timestamped, next to the originals), then writes the new one. A
        botched swap makes every trusting device distrust bump-mode connections at once, so the previous
        pair stays recoverable. Doesn't restart the proxy: see CA_CERT_RESTART_NOTICE.

        Both new files are written in full before either is renamed into place, so a failed write never
        leaves a certificate without its key (internal #463)."""
        cert, key = self._paths.cert, self._paths.key
        cert.parent.mkdir(parents=True, exist_ok=True)
        stamp = self._free_stamp()
        if cert.exists():
            # Private too: a file from before internal #819 may hold the key.
            PrivateFile(self._backup_name(cert, stamp)).write(cert.read_bytes())
        if key.exists():
            PrivateFile(self._backup_name(key, stamp)).write(key.read_bytes())

        new_key = PrivateFile(key).stage(pair.key_pem)
        new_cert = self._stage_certificate(pair.cert_pem)
        os.replace(new_key, key)
        os.replace(new_cert, cert)

    def take_out_private_key(self, conn) -> None:
        """Rewrites a certificate file that also holds a private key with its certificates only. The Events
        row comes first: once the file is clean, nothing shows that the key was ever in it."""
        cert = self._paths.cert
        if not cert.exists():
            return
        found = PublicCertificate(cert.read_bytes())
        published = found.pem()
        if published is None or not found.holds_private_key():
            return

        CaAudit(conn).key_was_published()
        os.replace(self._stage_certificate(published), cert)

    def _stage_certificate(self, cert_pem: bytes) -> Path:
        staged = self._paths.cert.with_name(self._paths.cert.name + ".tmp")
        staged.write_bytes(cert_pem)
        return staged

    @staticmethod
    def _backup_name(path: Path, stamp: str) -> Path:
        return path.with_name(f"{path.stem}.{stamp}.bak{path.suffix}")

    def _free_stamp(self) -> str:
        """The backup stamp, numbered when an earlier backup already has it: two replaces within one
        second wrote the second's backup over the first's, losing the pair from before both (internal #463)."""
        base = datetime.now(timezone.utc).strftime(BACKUP_STAMP_FORMAT)
        stamp, number = base, 1
        while any(self._backup_name(path, stamp).exists() for path in (self._paths.cert, self._paths.key)):
            number += 1
            stamp = f"{base}-{number}"
        return stamp

    def upload(self, cert_pem: bytes | None, key_pem: bytes | None) -> Notice:
        if not cert_pem or not key_pem:
            raise ServiceError("settings.ca.pick_both", "Pick both a certificate file and a private key file.")
        if len(cert_pem) > CA_UPLOAD_MAX_BYTES or len(key_pem) > CA_UPLOAD_MAX_BYTES:
            raise ServiceError("settings.ca.too_large", "That file is too large to be a certificate or key.")

        pair = CaPair(cert_pem, key_pem)
        problem = pair.problem()
        if problem:
            raise ServiceError(problem[0], problem[1])
        self.replace(pair)
        return chain(
            Notice("settings.ca.replaced", f"CA certificate replaced. {CA_CERT_RESTART_NOTICE}", level="warning"),
            self.left_out(pair))

    @staticmethod
    def left_out(pair: CaPair) -> list[Notice]:
        """What to say when the pair's certificate file held a private key too."""
        if not pair.key_was_with_certificate:
            return []
        return [Notice("settings.ca.key_left_out",
                       " The certificate file also held a private key. Only the certificate was kept from it, "
                       "because devices download that file.")]

    def regenerate(self, org: str, common_name: str) -> Notice:
        """A fresh self-signed CA with the same openssl invocation proxy/entrypoint.sh uses on first run
        (RSA 2048, SHA-256, 10 years, the two required extensions), admin-triggered."""
        org = (org or "").strip()[:CA_SUBJECT_MAX_LENGTH]
        common_name = (common_name or "").strip()[:CA_SUBJECT_MAX_LENGTH]
        if not org or not common_name:
            raise ServiceError("settings.ca.fields_required", "Org and Common Name can't be empty.")
        if CA_SUBJECT_UNSAFE.search(org) or CA_SUBJECT_UNSAFE.search(common_name):
            raise ServiceError("settings.ca.no_slash", 'Org and Common Name can\'t contain "/", "+" or "\\".')

        with tempfile.TemporaryDirectory() as tmp:
            cert_path = Path(tmp) / "ca_cert.pem"
            key_path = Path(tmp) / "ca_key.pem"
            result = _openssl(
                [
                    "req", "-new", "-newkey", CA_KEY, "-sha256", "-days", str(CA_VALID_DAYS), "-nodes",
                    "-x509", "-keyout", str(key_path), "-out", str(cert_path),
                    "-subj", f"/O={org}/CN={common_name}",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                ],
            )
            if result.returncode != 0 or not cert_path.exists() or not key_path.exists():
                log.error("CA cert regeneration failed: %s", result.stderr.decode("utf-8", "replace"))
                raise ServiceError("settings.ca.generate_failed",
                                   "Certificate generation failed -- see the dashboard container logs.",
                                   status=HTTPStatus.INTERNAL_SERVER_ERROR)
            self.replace(CaPair(cert_path.read_bytes(), key_path.read_bytes()))
        return Notice("settings.ca.regenerated", f"New CA certificate generated. {CA_CERT_RESTART_NOTICE}",
                      level="warning")
