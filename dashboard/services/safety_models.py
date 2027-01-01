"""The model files the box serves to managed phones for safety scanning
(internal #534, the internal design notes 4.9 and 7.1).

The box's set comes from a private release, checked and copied into the
models volume under each file's SHA-256, with the shipped.json that names
them (safety-models/install_box.py).
A phone asks for a file by that SHA-256, which its own app pins. The box
serves only a file its shipped.json lists for the box, and only once the
file's content was checked to match; it never fetches a model itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

from services.result import ServiceError

FOLDER = Path(os.environ.get("SAFETY_MODELS_DIR", "/models"))
# Written into the volume after the files (safety-models/install_box.py).
SHIPPED = Path(os.environ.get("SAFETY_MODELS_SHIPPED", str(FOLDER / "shipped.json")))

CONTENT_TYPE = "application/octet-stream"

_DIGEST = re.compile(r"[0-9a-f]{64}")
_CHUNK_BYTES = 1024 * 1024


class SafetyModels:
    """Which model files can be served, and where each one is."""

    # Files already checked, by path, with the size and change time they had then.
    _checked: dict[Path, tuple[int, int]] = {}
    _lock = threading.Lock()

    def __init__(self, shipped: Path | None = None, folder: Path | None = None) -> None:
        self._shipped = shipped or SHIPPED
        self._folder = folder or FOLDER

    def path(self, digest: str) -> Path:
        """The file to send for `digest`; 404 for one the box doesn't ship, or doesn't have as shipped."""
        if not _DIGEST.fullmatch(digest) or digest not in self._box_digests():
            raise self._missing()

        path = self._folder / digest

        if not path.is_file() or not self._matches(path, digest):
            raise self._missing()

        return path

    def _box_digests(self) -> set[str]:
        try:
            document = json.loads(self._shipped.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()

        return {item["sha256"] for item in document.get("files", []) if item.get("where") == "box"}

    def _matches(self, path: Path, digest: str) -> bool:
        stat = path.stat()
        seen = (stat.st_size, stat.st_mtime_ns)

        with self._lock:
            if self._checked.get(path) == seen:
                return True

        sha = hashlib.sha256()

        with path.open("rb") as source:
            while chunk := source.read(_CHUNK_BYTES):
                sha.update(chunk)

        if sha.hexdigest() != digest:
            return False

        with self._lock:
            self._checked[path] = seen

        return True

    @staticmethod
    def _missing() -> ServiceError:
        return ServiceError("managed.safety.no_model", "The box doesn't have that model file.", status=404)
