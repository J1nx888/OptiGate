"""Where the box keeps the photos safety scanning sent (internal #534 slice 2f,
the internal design notes 7.2). Each photo has its own random key,
wrapped by the stored-secrets key (common/stored_secrets.py). The wrapped
keys and the ciphertext are on two volumes, and neither is in the
database: deploys copy the database whole, and a key deleted from it would
live on in a copy. Destroying a photo destroys its wrapped key first.
Every part is encrypted before it touches a disk. A video's transcript
(step 4d) is sealed beside it under the same key, and goes with it.
"""
from __future__ import annotations

import base64
import os
import re
import secrets
import shutil
from pathlib import Path

import stored_secrets
from services.result import ServiceError

MEDIA = Path(os.environ.get("SAFETY_MEDIA_DIR", "/safety-media"))
KEYS = Path(os.environ.get("SAFETY_KEYS_DIR", "/safety-keys"))


class SafetyVault:
    """Seals, opens and destroys photos, each under a random name."""

    _TOKEN = re.compile(r"[0-9a-f]{32}")
    _TOKEN_BYTES = 16
    _KEY_BYTES = 32
    _NONCE_BYTES = 12
    _KEY_SUFFIX = ".key"
    _PARTIAL = ".partial"
    _OWNER_ONLY = 0o600
    _OWNER_ONLY_FOLDER = 0o700
    # What may be sealed beside a file's parts, by name.
    TRANSCRIPT = "transcript"
    _NAMED = frozenset((TRANSCRIPT,))

    def __init__(self, media: Path | None = None, keys: Path | None = None) -> None:
        self._media = media or MEDIA
        self._keys = keys or KEYS

    def create(self) -> str:
        token = secrets.token_hex(self._TOKEN_BYTES)
        key = base64.b64encode(secrets.token_bytes(self._KEY_BYTES)).decode("ascii")
        try:
            wrapped = stored_secrets.protect(self._name(token), key)
            self._folder(token).mkdir(mode=self._OWNER_ONLY_FOLDER)
            self._write(self._key_file(token), wrapped.encode("ascii"))
        except (OSError, stored_secrets.StoredSecretError) as error:
            self.destroy(token)
            raise self._unavailable() from error
        return token

    def seal(self, token: str, index: int | str, data: bytes) -> None:
        nonce = secrets.token_bytes(self._NONCE_BYTES)
        try:
            sealed = self._cipher(token).encrypt(nonce, data, self._bound_to(token, index))
            self._write(self._part(token, index), nonce + sealed)
        except (OSError, stored_secrets.StoredSecretError) as error:
            raise self._unavailable() from error

    def open(self, token: str, parts: int) -> bytes:
        return b"".join(self.open_part(token, index) for index in range(parts))

    def open_part(self, token: str, index: int | str) -> bytes:
        """One part, decrypted in memory: a video is never opened whole."""
        from cryptography.exceptions import InvalidTag

        try:
            blob = self._part(token, index).read_bytes()
            return self._cipher(token).decrypt(blob[:self._NONCE_BYTES], blob[self._NONCE_BYTES:],
                                               self._bound_to(token, index))
        except (OSError, InvalidTag, stored_secrets.StoredSecretError) as error:
            raise self._unavailable() from error

    def seal_named(self, token: str, name: str, data: bytes) -> None:
        """Something that goes with the file, sealed under its key (a video's transcript)."""
        self.seal(token, self._named(name), data)

    def open_named(self, token: str, name: str) -> bytes | None:
        """None when nothing of that name was sealed."""
        if not self._part(token, self._named(name)).exists():
            return None
        return self.open_part(token, self._named(name))

    def key(self, token: str) -> str:
        """The file's own key, unwrapped (base64), for the safety worker's job: it decrypts the file itself,
        in memory, and never sees the wrapping key."""
        try:
            wrapped = self._key_file(token).read_text(encoding="ascii")
            return stored_secrets.reveal(self._name(token), wrapped)
        except (OSError, stored_secrets.StoredSecretError) as error:
            raise self._unavailable() from error

    def destroy(self, token: str) -> None:
        """The wrapped key first: without it nothing left behind can be opened."""
        key = self._key_file(token)
        key.unlink(missing_ok=True)
        key.with_name(key.name + self._PARTIAL).unlink(missing_ok=True)
        folder = self._folder(token)
        if folder.exists():
            shutil.rmtree(folder)

    def tokens(self) -> set[str]:
        """Every photo either volume holds anything of."""
        names = {path.name for path in self._media.iterdir()}
        names |= {path.name.split(".")[0] for path in self._keys.iterdir()}
        return {name for name in names if self._TOKEN.fullmatch(name)}

    def _cipher(self, token: str):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        wrapped = self._key_file(token).read_text(encoding="ascii")
        return AESGCM(base64.b64decode(stored_secrets.reveal(self._name(token), wrapped)))

    def _named(self, name: str) -> str:
        if name not in self._NAMED:
            raise ValueError("nothing of that name goes with a file")
        return name

    def _write(self, path: Path, data: bytes) -> None:
        partial = path.with_name(path.name + self._PARTIAL)
        partial.unlink(missing_ok=True)
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), self._OWNER_ONLY)
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(partial, path)

    def _folder(self, token: str) -> Path:
        if not self._TOKEN.fullmatch(token):
            raise ValueError("a photo's name is 32 hex digits")
        return self._media / token

    def _part(self, token: str, index: int | str) -> Path:
        return self._folder(token) / str(index)

    def _key_file(self, token: str) -> Path:
        return self._keys / (self._folder(token).name + self._KEY_SUFFIX)

    @staticmethod
    def _name(token: str) -> str:
        return f"safety-media:{token}"

    @staticmethod
    def _bound_to(token: str, index: int | str) -> bytes:
        return f"optigate-safety-media:{token}:{index}".encode("ascii")

    @staticmethod
    def _unavailable() -> ServiceError:
        return ServiceError("managed.safety.no_vault", "The box can't store or open that photo now.", status=503)


class SealedReader:
    """Reads any span of a sealed file, opening only the parts it covers."""

    def __init__(self, vault: SafetyVault, token: str, size: int, part_bytes: int) -> None:
        if size <= 0 or part_bytes <= 0:
            raise ValueError("a sealed file has a size and parts")
        self._vault = vault
        self._token = token
        self.size = size
        self._part_bytes = part_bytes
        self._held: tuple[int, bytes] | None = None

    def read(self, offset: int, length: int) -> bytes:
        end = min(offset + length, self.size)
        pieces = []
        at = offset
        while at < end:
            index, within = divmod(at, self._part_bytes)
            piece = self._part(index)[within:within + end - at]
            pieces.append(piece)
            at += len(piece)
        return b"".join(pieces)

    def parts(self):
        """Every part in order, for reading the whole file once."""
        for index in range(-(-self.size // self._part_bytes)):
            yield self._part(index)

    def _part(self, index: int) -> bytes:
        if self._held is None or self._held[0] != index:
            self._held = (index, self._vault.open_part(self._token, index))
        return self._held[1]
