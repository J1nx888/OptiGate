"""The phone setup kit (docs/features/phone-setup.md): one zip with the app
release the box offers and the scripts that put it on a phone over USB, so a
parent needs nothing else on the computer."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import BinaryIO

from services.managed_app import AppReleases
from services.result import ServiceError

SCRIPTS = Path(__file__).resolve().parent.parent / "phone_setup"

# Unix file modes for the zip's entries, so a Mac or Linux unzip keeps the shell script runnable.
RUNNABLE = 0o100755
READABLE = 0o100644
MODE_SHIFT = 16
UNIX_SYSTEM = 3


class PhoneSetupKit:
    """Writes the kit for the release on offer; refuses when there is none."""

    APK_NAME = "optigate.apk"
    VERSION_NAME = "app-version.txt"
    RUNNABLE_SUFFIXES = (".sh", ".cmd")

    def __init__(self, releases: AppReleases, scripts: Path = SCRIPTS) -> None:
        release = releases.offer()
        if release is None:
            raise ServiceError("managed.no_app", "No app has been uploaded.", status=404)

        self._apk = releases.path
        self._version_code = release["version_code"]
        self._version_name = release["version_name"]
        self._scripts = sorted(path for path in scripts.iterdir() if path.is_file())

    def file_name(self) -> str:
        return f"optigate-phone-setup-{self._version_name}.zip"

    def write(self, target: BinaryIO) -> None:
        with zipfile.ZipFile(target, "w") as kit:
            for script in self._scripts:
                kit.writestr(self._entry(script.name, zipfile.ZIP_DEFLATED), script.read_bytes())

            kit.writestr(self._entry(self.VERSION_NAME, zipfile.ZIP_DEFLATED), self._versions())

            # The APK is compressed already; stored, it streams from disk without a second copy in memory.
            with self._apk.open("rb") as apk, kit.open(self._entry(self.APK_NAME, zipfile.ZIP_STORED), "w") as entry:
                shutil.copyfileobj(apk, entry)

    def _versions(self) -> str:
        return f"version_code={self._version_code}\r\nversion_name={self._version_name}\r\n"

    def _entry(self, name: str, compression: int) -> zipfile.ZipInfo:
        entry = zipfile.ZipInfo(name)
        entry.compress_type = compression
        entry.create_system = UNIX_SYSTEM
        mode = RUNNABLE if name.endswith(self.RUNNABLE_SUFFIXES) else READABLE
        entry.external_attr = mode << MODE_SHIFT

        return entry
