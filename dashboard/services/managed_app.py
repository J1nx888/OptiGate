"""The OptiGate app's updates from the box (internal #214 Phase 2 slice 2,
the internal design notes, "Updates").

A parent uploads a signed release APK on Integrations > Away from home;
managed phones fetch it through the app's API (managed_api.py) and
install it. Android refuses an update not signed with the installed
app's key, and the app checks the version goes up, so the box's checks
are there to catch a wrong file early: the package, a version higher
than the last upload, a v2/v3 signature, and the same signing
certificate as the first upload. The box reads the certificate but does
not verify the signature; the phone does.
"""
from __future__ import annotations

import hashlib
import io
import os
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import db
from services.app_updates import AppUpdateEvents
from services.result import Notice, ServiceError

PACKAGE = "org.optigate.app"
# The app carries safety scanning's models and ONNX Runtime for every CPU
# type (internal #534, about 120 MB), with room for the next. Above the
# dashboard's request limit, so the upload route alone raises its own
# (UPLOAD_LIMIT_BYTES). The largest request the dashboard takes.
MAX_APK_BYTES = 200 * 1024 * 1024
# The multipart form around the file.
UPLOAD_LIMIT_BYTES = MAX_APK_BYTES + 1024 * 1024
APK_CONTENT_TYPE = "application/vnd.android.package-archive"
MANIFEST = "AndroidManifest.xml"
# A real manifest is a few kilobytes; this stops a zip bomb.
MAX_MANIFEST_BYTES = 1024 * 1024
# What zipfile raises for a file that is a zip but not one it can read:
# encrypted (RuntimeError), an unknown compression (NotImplementedError),
# corrupt data (zlib.error) or cut short (EOFError). All mean the same
# to a parent as a file that isn't a zip at all (internal #463).
UNREADABLE_ZIP_ERRORS = (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, zlib.error, EOFError)


def _wrong_file(code: str, text: str, **params: str | int) -> ServiceError:
    return ServiceError(f"managed.app.{code}", text, params=params, field="apk")


class BinaryManifest:
    """The few attributes the box needs from an APK's compiled
    AndroidManifest.xml (Android's binary XML): the manifest element's
    package, versionCode and versionName."""

    CHUNK_STRING_POOL = 0x0001
    CHUNK_XML = 0x0003
    CHUNK_START_ELEMENT = 0x0102
    UTF8_FLAG = 0x100
    TYPE_STRING = 0x03
    TYPE_INT_DEC = 0x10
    TYPE_INT_HEX = 0x11
    NO_INDEX = 0xFFFFFFFF
    CHUNK_HEADER = struct.Struct("<HHI")
    ATTRIBUTE = struct.Struct("<IIIHBBI")
    ELEMENT_HEADER_BYTES = 16

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._strings: list[str] = []
        self.attributes: dict[str, object] = {}

        try:
            self._parse()
        except (struct.error, IndexError, UnicodeDecodeError):
            raise _wrong_file("unreadable", "The app's manifest can't be read.") from None

    def _parse(self) -> None:
        kind, header_size, _size = self.CHUNK_HEADER.unpack_from(self._data, 0)
        if kind != self.CHUNK_XML:
            raise _wrong_file("not_apk", "That file isn't an Android app.")

        offset = header_size
        while offset < len(self._data):
            kind, header_size, size = self.CHUNK_HEADER.unpack_from(self._data, offset)
            if size < self.CHUNK_HEADER.size:
                raise _wrong_file("unreadable", "The app's manifest can't be read.")

            if kind == self.CHUNK_STRING_POOL:
                self._strings = self._string_pool(offset)
            elif kind == self.CHUNK_START_ELEMENT:
                self.attributes = self._element_attributes(offset, header_size)
                return

            offset += size

        raise _wrong_file("unreadable", "The app's manifest can't be read.")

    def _string_pool(self, start: int) -> list[str]:
        _kind, header_size, _size, count, _styles, flags, strings_start, _styles_start = struct.unpack_from(
            "<HHIIIIII", self._data, start)
        offsets = struct.unpack_from(f"<{count}I", self._data, start + header_size)
        utf8 = bool(flags & self.UTF8_FLAG)

        return [self._string(start + strings_start + each, utf8) for each in offsets]

    def _string(self, at: int, utf8: bool) -> str:
        if utf8:
            at += self._utf8_length_bytes(at)
            length, at = self._utf8_length(at)
            return self._data[at:at + length].decode("utf-8")

        length = struct.unpack_from("<H", self._data, at)[0]
        at += 2
        if length & 0x8000:
            length = ((length & 0x7FFF) << 16) | struct.unpack_from("<H", self._data, at)[0]
            at += 2

        return self._data[at:at + length * 2].decode("utf-16-le")

    def _utf8_length_bytes(self, at: int) -> int:
        """Skips the length in UTF-16 units, which comes first."""
        return 2 if self._data[at] & 0x80 else 1

    def _utf8_length(self, at: int) -> tuple[int, int]:
        first = self._data[at]
        if first & 0x80:
            return ((first & 0x7F) << 8) | self._data[at + 1], at + 2

        return first, at + 1

    def _element_attributes(self, start: int, header_size: int) -> dict[str, object]:
        body = start + header_size
        attribute_start, attribute_size, count = struct.unpack_from("<HHH", self._data, body + 8)
        found: dict[str, object] = {}

        for index in range(count):
            at = body + attribute_start + index * attribute_size
            _ns, name, raw, _value_size, _zero, value_type, value = self.ATTRIBUTE.unpack_from(self._data, at)
            key = self._strings[name]

            if value_type in (self.TYPE_INT_DEC, self.TYPE_INT_HEX):
                found[key] = value
            elif value_type == self.TYPE_STRING:
                found[key] = self._strings[value]
            elif raw != self.NO_INDEX:
                found[key] = self._strings[raw]

        return found


class SigningBlock:
    """The APK Signing Block before the zip's central directory, where
    apksigner puts the v2 and v3 signatures. Only the first signer's
    certificate is read: its SHA-256 identifies the release key."""

    MAGIC = b"APK Sig Block 42"
    V2_ID = 0x7109871A
    V3_ID = 0xF05368C0
    EOCD_MAGIC = b"PK\x05\x06"
    EOCD_BYTES = 22
    MAX_COMMENT = 0xFFFF
    CD_OFFSET_IN_EOCD = 16
    FOOTER_BYTES = 24

    def __init__(self, apk: bytes) -> None:
        self._apk = apk

    def certificate_sha256(self) -> str:
        try:
            pairs = self._pairs()
            value = pairs.get(self.V3_ID) or pairs.get(self.V2_ID)
            if value is None:
                raise _wrong_file("unsigned", "The app isn't signed. Sign it on your PC first.")

            certificate = self._first_certificate(value)
        except (struct.error, IndexError):
            raise _wrong_file("unreadable", "The app's signature can't be read.") from None

        return hashlib.sha256(certificate).hexdigest()

    def _pairs(self) -> dict[int, bytes]:
        eocd = self._apk.rfind(self.EOCD_MAGIC, max(0, len(self._apk) - self.EOCD_BYTES - self.MAX_COMMENT))
        if eocd < 0:
            raise _wrong_file("not_apk", "That file isn't an Android app.")

        central_directory = struct.unpack_from("<I", self._apk, eocd + self.CD_OFFSET_IN_EOCD)[0]
        footer = central_directory - self.FOOTER_BYTES
        if footer < 0 or self._apk[footer + 8:central_directory] != self.MAGIC:
            return {}

        block_size = struct.unpack_from("<Q", self._apk, footer)[0]
        if block_size > footer:
            raise _wrong_file("unreadable", "The app's signature can't be read.")

        at = central_directory - block_size
        end = footer
        pairs: dict[int, bytes] = {}

        while at < end:
            length = struct.unpack_from("<Q", self._apk, at)[0]
            pair_id = struct.unpack_from("<I", self._apk, at + 8)[0]
            pairs[pair_id] = self._apk[at + 12:at + 8 + length]
            at += 8 + length

        return pairs

    @staticmethod
    def _prefixed(data: bytes, at: int) -> tuple[bytes, int]:
        length = struct.unpack_from("<I", data, at)[0]
        if at + 4 + length > len(data):
            raise IndexError("length past the end")

        return data[at + 4:at + 4 + length], at + 4 + length

    def _first_certificate(self, value: bytes) -> bytes:
        """signers > signer > signed data > (digests, certificates) > certificate."""
        signers, _ = self._prefixed(value, 0)
        signer, _ = self._prefixed(signers, 0)
        signed_data, _ = self._prefixed(signer, 0)
        _digests, at = self._prefixed(signed_data, 0)
        certificates, _ = self._prefixed(signed_data, at)
        certificate, _ = self._prefixed(certificates, 0)

        return certificate


@dataclass(frozen=True)
class ApkFile:
    """An uploaded release APK and what the box read from it."""

    data: bytes
    package: str
    version_code: int
    version_name: str
    signer_sha256: str

    @classmethod
    def read(cls, data: bytes | None) -> ApkFile:
        if not data:
            raise _wrong_file("no_file", "Choose the signed APK to upload.")
        if len(data) > MAX_APK_BYTES:
            raise _wrong_file("too_large", "That file is too large for the OptiGate app.")

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entry = archive.getinfo(MANIFEST)
                if entry.file_size > MAX_MANIFEST_BYTES:
                    raise _wrong_file("unreadable", "The app's manifest can't be read.")

                manifest = archive.read(entry)
        except UNREADABLE_ZIP_ERRORS:
            raise _wrong_file("not_apk", "That file isn't an Android app.") from None

        attributes = BinaryManifest(manifest).attributes
        version_code = attributes.get("versionCode")
        if not isinstance(version_code, int):
            raise _wrong_file("no_version", "The app has no version number.")

        return cls(
            data=data,
            package=str(attributes.get("package", "")),
            version_code=version_code,
            version_name=str(attributes.get("versionName", "")),
            signer_sha256=SigningBlock(data).certificate_sha256(),
        )

    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


class AppReleases:
    """The one release phones are offered: its file next to the database,
    and a managed_app row describing it. The first upload's signing
    certificate is kept until a parent removes the release."""

    FILE_NAME = "optigate.apk"
    DIRECTORY_NAME = "managed-app"

    def __init__(self, conn: sqlite3.Connection, directory: Path | None = None) -> None:
        self._conn = conn
        self._directory = directory or db.DB_PATH.parent / self.DIRECTORY_NAME

    @property
    def path(self) -> Path:
        return self._directory / self.FILE_NAME

    def current(self) -> dict | None:
        row = self._conn.execute(
            "SELECT version_code, version_name, sha256, size, signer_sha256, uploaded_at FROM managed_app WHERE id = 1"
        ).fetchone()

        return dict(row) if row is not None else None

    def offer(self) -> dict | None:
        """What a phone is told: enough to decide and to check the download."""
        release = self.current()
        if release is None or not self.path.is_file():
            return None

        return {key: release[key] for key in ("version_code", "version_name", "sha256", "size")}

    def offered_version(self) -> int | None:
        """The version on offer, sent in each policy so a phone updates at its next check-in."""
        offer = self.offer()

        return None if offer is None else offer["version_code"]

    def upload(self, data: bytes | None, viewer: str) -> Notice:
        apk = ApkFile.read(data)
        if apk.package != PACKAGE:
            raise _wrong_file("other_app", f"That APK is {apk.package}, not the OptiGate app.", package=apk.package)

        staged = self._stage(apk.data)
        try:
            # The write lock is held from the checks to the file swap, so
            # two uploads at once can't both pass the checks against the
            # same old release, and the row and the file always describe
            # the same upload (internal #463).
            with db.transaction(self._conn):
                self._check_follows(apk, self.current())
                self._conn.execute(
                    "INSERT INTO managed_app (id, version_code, version_name, sha256, size, signer_sha256, uploaded_at) "
                    "VALUES (1, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET version_code = excluded.version_code, "
                    "version_name = excluded.version_name, sha256 = excluded.sha256, size = excluded.size, "
                    "signer_sha256 = excluded.signer_sha256, uploaded_at = excluded.uploaded_at",
                    (apk.version_code, apk.version_name, apk.sha256(), len(apk.data), apk.signer_sha256, db.now_iso()),
                )
                os.replace(staged, self.path)
        finally:
            staged.unlink(missing_ok=True)
        AppUpdateEvents(self._conn).uploaded(viewer, apk.version_name)

        return Notice("managed.app.uploaded",
                      f"Version {apk.version_name} is ready. Managed phones install it at their next check-in, within a few minutes while they are on.",
                      {"version": apk.version_name})

    @staticmethod
    def _check_follows(apk: ApkFile, current: dict | None) -> None:
        """Phones only take an update signed with the same key and a higher version."""
        if current is None:
            return
        if apk.signer_sha256 != current["signer_sha256"]:
            raise _wrong_file("other_key", "That APK is signed with a different key from the last one. Phones would refuse it.")
        if apk.version_code <= current["version_code"]:
            raise _wrong_file("not_newer", f"That APK isn't newer than version {current['version_name']}.",
                              version=current["version_name"])

    def remove(self, viewer: str) -> Notice:
        current = self.current()
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM managed_app WHERE id = 1")
            # Inside the lock, so an upload can't land between the two.
            self.path.unlink(missing_ok=True)
        if current is not None:
            AppUpdateEvents(self._conn).removed(viewer, current["version_name"])

        return Notice("managed.app.removed",
                      "The app was removed from the box. The next upload sets the signing key again.")

    def _stage(self, data: bytes) -> Path:
        """The upload written whole to a file of its own beside the
        release, ready to swap in. Each upload gets its own name, so two at
        once never write into one file; a phone downloading meanwhile keeps
        the old release."""
        self._directory.mkdir(mode=0o750, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self._directory, prefix=self.FILE_NAME + ".", suffix=".partial")
        staged = Path(name)

        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            staged.unlink(missing_ok=True)
            raise

        return staged
