"""common/secret_envelope.py: the passphrase-encrypted envelope a full backup
keeps its secrets in (internal #176), and docs/security/decrypt_backup.py, the
stand-alone reader that must keep opening it."""
from __future__ import annotations

import base64
import io
import json
import runpy
import zipfile
from pathlib import Path

import pytest

import secret_envelope

# Cheap settings so the suite stays fast; the defaults get one test each.
FAST = {"kdf": "scrypt", "n": 2 ** 14, "r": 8, "p": 1}
PASSPHRASE = "correct horse battery staple"
SECRET = b'{"yt_api_key": "AIzaSECRET"}'


def _header(blob: bytes) -> tuple[dict, int]:
    end = blob.index(b"\n", len(secret_envelope.MAGIC))
    return json.loads(blob[len(secret_envelope.MAGIC):end]), end + 1


def _with_header(blob: bytes, **changes) -> bytes:
    header, body_start = _header(blob)
    header.update(changes)
    line = json.dumps(header, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    return secret_envelope.MAGIC + line + blob[body_start:]


def test_round_trip_and_nothing_readable_in_between():
    blob = secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST)
    assert blob.startswith(secret_envelope.MAGIC)
    assert b"AIzaSECRET" not in blob and PASSPHRASE.encode() not in blob
    assert secret_envelope.open_sealed(blob, PASSPHRASE) == SECRET


@pytest.mark.parametrize("kdf", [secret_envelope.ARGON2ID, secret_envelope.SCRYPT])
def test_the_real_settings_round_trip(kdf):
    blob = secret_envelope.seal(SECRET, PASSPHRASE, kdf=kdf)
    assert _header(blob)[0]["kdf"] == kdf["kdf"]
    assert secret_envelope.open_sealed(blob, PASSPHRASE) == SECRET


def test_the_default_is_argon2id_with_the_documented_settings():
    header, _ = _header(secret_envelope.seal(SECRET, PASSPHRASE))
    assert {k: header[k] for k in ("v", "cipher", "kdf", "memory_kib", "iterations", "lanes")} == {
        "v": 1, "cipher": "AES-256-GCM", "kdf": "argon2id", "memory_kib": 65536, "iterations": 3, "lanes": 4}
    assert len(base64.b64decode(header["salt"])) == 16


def test_scrypt_is_the_fallback_without_argon2id(monkeypatch):
    monkeypatch.setattr(secret_envelope, "_argon2id_available", lambda: False)
    monkeypatch.setattr(secret_envelope, "SCRYPT", FAST)
    blob = secret_envelope.seal(SECRET, PASSPHRASE)
    assert _header(blob)[0]["kdf"] == "scrypt"
    assert secret_envelope.open_sealed(blob, PASSPHRASE) == SECRET


def test_every_envelope_has_its_own_salt_and_nonce():
    first = secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST)
    second = secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST)
    assert _header(first)[0]["salt"] != _header(second)[0]["salt"]
    assert first[_header(first)[1]:] != second[_header(second)[1]:]


def test_a_wrong_passphrase_opens_nothing():
    blob = secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST)
    for wrong in ("", "correct horse battery stapl", PASSPHRASE + " "):
        with pytest.raises(secret_envelope.WrongPassphrase):
            secret_envelope.open_sealed(blob, wrong)


def test_the_same_passphrase_typed_as_different_unicode_forms_opens_it():
    blob = secret_envelope.seal(SECRET, "café au lait ok", kdf=FAST)  # e-acute as one character
    assert secret_envelope.open_sealed(blob, "café au lait ok") == SECRET  # e + combining accent


def test_any_change_to_the_file_is_detected():
    blob = secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST)
    _, body_start = _header(blob)
    for position in (body_start, body_start + 12, len(blob) - 1):  # nonce, ciphertext, tag
        changed = bytearray(blob)
        changed[position] ^= 1
        with pytest.raises(secret_envelope.WrongPassphrase):
            secret_envelope.open_sealed(bytes(changed), PASSPHRASE)
    # The header is authenticated too: the same key, another header line.
    with pytest.raises(secret_envelope.WrongPassphrase):
        secret_envelope.open_sealed(_with_header(blob, note="added"), PASSPHRASE)
    with pytest.raises(secret_envelope.WrongPassphrase):
        secret_envelope.open_sealed(blob[:-1], PASSPHRASE)


@pytest.mark.parametrize("blob", [
    b"", b"PK\x03\x04 not ours", secret_envelope.MAGIC, secret_envelope.MAGIC + b"{not json}\n" + b"x" * 40,
    secret_envelope.MAGIC + b"[]\n" + b"x" * 40, secret_envelope.MAGIC + b"x" * 5000,
])
def test_a_file_that_is_not_an_envelope_is_refused(blob):
    with pytest.raises(secret_envelope.EnvelopeError):
        secret_envelope.open_sealed(blob, PASSPHRASE)


@pytest.mark.parametrize("changes", [
    {"v": 2},
    {"cipher": "AES-128-ECB"},
    {"kdf": "md5"},
    {"salt": "AAAA"},
    {"salt": "not base64!"},
    # Settings a crafted file could use to exhaust memory or time.
    {"n": 2 ** 26}, {"n": 2 ** 14 + 1}, {"n": True}, {"r": 64}, {"p": 64}, {"n": 2 ** 20, "r": 16},
    {"kdf": "argon2id", "memory_kib": 64 * 1024 * 1024, "iterations": 3, "lanes": 4},
    {"kdf": "argon2id", "memory_kib": 65536, "iterations": 10 ** 6, "lanes": 4},
    {"kdf": "argon2id", "memory_kib": 65536, "iterations": 3, "lanes": "4"},
])
def test_unsupported_or_abusive_header_settings_are_refused_before_any_work(changes):
    blob = _with_header(secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST), **changes)
    with pytest.raises(secret_envelope.EnvelopeError) as excinfo:
        secret_envelope.open_sealed(blob, PASSPHRASE)
    assert not isinstance(excinfo.value, secret_envelope.WrongPassphrase)


# ---- the stand-alone reader in docs/ ----

DECRYPT_SCRIPT = Path(__file__).resolve().parent.parent / "docs" / "security" / "decrypt_backup.py"


def _run_script(monkeypatch, capsys, args, passphrase=PASSPHRASE):
    monkeypatch.setenv("OPTIGATE_BACKUP_PASSPHRASE", passphrase)
    module = runpy.run_path(str(DECRYPT_SCRIPT))
    code = module["main"](args)
    return code, capsys.readouterr().out


@pytest.mark.parametrize("kdf", [secret_envelope.ARGON2ID, FAST])
def test_the_stand_alone_script_opens_a_backup_the_dashboard_made(monkeypatch, capsys, tmp_path, kdf):
    """The same zip layout services/settings_backup.BackupExport.zip() writes."""
    path = tmp_path / "backup.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("config.json", "{}")
        zf.writestr("secrets.enc", secret_envelope.seal(SECRET, PASSPHRASE, kdf=kdf))
    code, out = _run_script(monkeypatch, capsys, [str(path)])
    assert code == 0 and json.loads(out) == json.loads(SECRET)

    target = tmp_path / "secrets.json"
    code, out = _run_script(monkeypatch, capsys, [str(path), "--out", str(target)])
    assert code == 0 and "AIzaSECRET" not in out
    assert json.loads(target.read_text(encoding="utf-8")) == json.loads(SECRET)


def test_the_stand_alone_script_refuses_a_wrong_passphrase_and_a_plain_backup(monkeypatch, capsys, tmp_path):
    sealed = tmp_path / "secrets.enc"
    sealed.write_bytes(secret_envelope.seal(SECRET, PASSPHRASE, kdf=FAST))
    with pytest.raises(SystemExit, match="Wrong passphrase"):
        _run_script(monkeypatch, capsys, [str(sealed)], passphrase="nope")
    plain = io.BytesIO()
    with zipfile.ZipFile(plain, "w") as zf:
        zf.writestr("config.json", "{}")
    config_only = tmp_path / "config-only.zip"
    config_only.write_bytes(plain.getvalue())
    with pytest.raises(SystemExit, match="configuration-only"):
        _run_script(monkeypatch, capsys, [str(config_only)])
