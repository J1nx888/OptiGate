"""A stored video read part by part, each decrypted in memory (internal #534 step
4d; dashboard/services/safety_vault.py seals them): AES-256-GCM, a 12-byte
nonce before each part, each part bound to its video and its place. The
worker mounts the vault read-only and never sees a wrapped key: the
dashboard leaves this video's own key in the job."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from safety_worker.jobs import Job


class SealedVideo:

    _NONCE_BYTES = 12

    def __init__(self, media: Path, job: Job) -> None:
        self._folder = media / job.token
        self._job = job

    def parts(self) -> Iterator[bytes]:
        """Raises ValueError for a part that is missing or doesn't open."""
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        cipher = AESGCM(self._job.key)
        total = 0
        for index in range(self._job.parts):
            try:
                blob = (self._folder / str(index)).read_bytes()
                part = cipher.decrypt(blob[:self._NONCE_BYTES], blob[self._NONCE_BYTES:], self._bound_to(index))
            except (OSError, InvalidTag) as error:
                raise ValueError(f"part {index} doesn't open") from error
            total += len(part)
            yield part
        if total != self._job.size:
            raise ValueError("the video isn't the size its job says")

    def _bound_to(self, index: int) -> bytes:
        return f"optigate-safety-media:{self._job.token}:{index}".encode("ascii")
