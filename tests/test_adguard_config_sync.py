"""dashboard/adguard_config_sync.py hands a new AdGuard admin login to
adguard/entrypoint.sh through a pending-login file, and the entrypoint's
_apply_pending_login() writes it into AdGuardHome.yaml while AdGuard is
stopped (internal #55). The Python half is tested directly; the shell half is
extracted from the entrypoint and run with `sh`, the same way
test_adguard_ratelimit.py tests its sed edit."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import bcrypt
import pytest
import yaml

import adguard_config_sync as sync

ENTRYPOINT = Path(__file__).resolve().parent.parent / "adguard" / "entrypoint.sh"
needs_sh = pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")


def _write_conf(path, users=None, **extra):
    data = {"users": users if users is not None else [{"name": "admin", "password": "$2a$10$oldhash"}]}
    data.update(extra)
    path.write_text(yaml.safe_dump(data, default_flow_style=False, sort_keys=False), encoding="utf-8")
    return path


def _setup(tmp_path):
    """An AdGuardHome.yaml plus the empty handoff file the entrypoint
    pre-creates next to it."""
    conf = _write_conf(tmp_path / "AdGuardHome.yaml")
    (tmp_path / sync.PENDING_LOGIN_NAME).write_text("", encoding="utf-8")
    return conf


def _pending_lines(conf):
    return (conf.parent / sync.PENDING_LOGIN_NAME).read_text(encoding="utf-8").splitlines()


# ------------------------------------------------------------------
# Python half: the handoff file
# ------------------------------------------------------------------

def test_sync_writes_username_and_a_verifiable_hash_to_the_handoff_file(tmp_path):
    conf = _setup(tmp_path)
    before = conf.read_text()

    sync.sync_adguard_credentials("newadmin", "newpass123", conf_path=conf)

    name_line, hash_line = _pending_lines(conf)
    assert json.loads(name_line) == "newadmin"
    assert bcrypt.checkpw(b"newpass123", hash_line.encode())
    # AdGuardHome.yaml itself is left alone: a running AdGuard would
    # overwrite an edit there (internal #55).
    assert conf.read_text() == before


def test_sync_encodes_an_unusual_username_as_one_json_line(tmp_path):
    conf = _setup(tmp_path)
    sync.sync_adguard_credentials('mom "admin" \\ #1', "pw", conf_path=conf)
    name_line, _ = _pending_lines(conf)
    assert json.loads(name_line) == 'mom "admin" \\ #1'


def test_sync_overwrites_an_unapplied_earlier_login(tmp_path):
    conf = _setup(tmp_path)
    sync.sync_adguard_credentials("first", "pw1", conf_path=conf)
    sync.sync_adguard_credentials("second", "pw2", conf_path=conf)
    name_line, hash_line = _pending_lines(conf)
    assert json.loads(name_line) == "second"
    assert bcrypt.checkpw(b"pw2", hash_line.encode())


def test_sync_raises_when_config_file_does_not_exist(tmp_path):
    with pytest.raises(sync.AdGuardConfigSyncError, match="doesn't exist yet"):
        sync.sync_adguard_credentials("newadmin", "newpass123", conf_path=tmp_path / "does-not-exist.yaml")


def test_sync_raises_when_the_handoff_file_is_missing(tmp_path):
    """An adguard container from before this change never creates it;
    the admin must be told to update it, not silently ignored."""
    conf = _write_conf(tmp_path / "AdGuardHome.yaml")
    with pytest.raises(sync.AdGuardConfigSyncError, match="predates this version"):
        sync.sync_adguard_credentials("newadmin", "newpass123", conf_path=conf)


def test_sync_rejects_a_password_bcrypt_cannot_hash(tmp_path):
    """bcrypt 5 raises ValueError past 72 bytes; that must surface as the
    module's own error so update_admin() reports it (internal #117)."""
    conf = _setup(tmp_path)
    with pytest.raises(sync.AdGuardConfigSyncError):
        sync.sync_adguard_credentials("admin", "x" * 73, conf_path=conf)
    assert _pending_lines(conf) == []


def test_sync_retries_a_transient_permission_error(tmp_path, monkeypatch):
    """AdGuard resets permissions in its conf directory at startup and on
    config saves; the entrypoint's repair loop restores them within a few
    seconds, so a PermissionError that clears up must be retried."""
    monkeypatch.setattr(sync, "_PERMISSION_RETRY_DELAY_SECONDS", 0)
    conf = _setup(tmp_path)
    real_open = open
    calls = {"n": 0}

    def flaky_open(file, *a, **kw):
        if Path(file).name == sync.PENDING_LOGIN_NAME:
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("simulated transient permission error")
        return real_open(file, *a, **kw)

    monkeypatch.setattr("builtins.open", flaky_open)
    sync.sync_adguard_credentials("newadmin", "newpass123", conf_path=conf)

    assert calls["n"] == 3
    assert json.loads(_pending_lines(conf)[0]) == "newadmin"


def test_sync_gives_up_after_repeated_permission_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "_PERMISSION_RETRY_DELAY_SECONDS", 0)
    conf = _setup(tmp_path)
    real_open = open

    def denied(file, *a, **kw):
        if Path(file).name == sync.PENDING_LOGIN_NAME:
            raise PermissionError("simulated permanent permission error")
        return real_open(file, *a, **kw)

    monkeypatch.setattr("builtins.open", denied)
    with pytest.raises(sync.AdGuardConfigSyncError, match="couldn't write"):
        sync.sync_adguard_credentials("newadmin", "newpass123", conf_path=conf)


def test_each_call_generates_a_fresh_salt(tmp_path):
    conf = _setup(tmp_path)
    sync.sync_adguard_credentials("admin", "samepassword", conf_path=conf)
    first_hash = _pending_lines(conf)[1]
    sync.sync_adguard_credentials("admin", "samepassword", conf_path=conf)
    second_hash = _pending_lines(conf)[1]
    assert first_hash != second_hash
    assert bcrypt.checkpw(b"samepassword", second_hash.encode())


# ------------------------------------------------------------------
# Shell half: adguard/entrypoint.sh's _apply_pending_login()
# ------------------------------------------------------------------

def _apply_function() -> str:
    text = ENTRYPOINT.read_text(encoding="utf-8")
    match = re.search(r"^_apply_pending_login\(\) \{\n.*?^\}\n", text, flags=re.S | re.M)
    assert match, "_apply_pending_login() is missing from adguard/entrypoint.sh"
    return match.group(0)


def _apply(conf: Path) -> subprocess.CompletedProcess:
    pending = conf.parent / sync.PENDING_LOGIN_NAME
    script = f'CONF="{conf.as_posix()}"\nPENDING="{pending.as_posix()}"\n{_apply_function()}\n_apply_pending_login\n'
    return subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)


# A real AdGuardHome.yaml has other top-level keys after `users`, and
# other indented lines that look similar; only users[0] may change.
REALISTIC_CONF = """http:
  address: 127.0.0.1:3000
users:
  - name: admin
    password: $2a$10$oldoldoldoldoldoldoldoOoldoldoldoldoldoldoldoldoldoldol
auth_attempts: 5
dns:
  name: not-a-user
  password: not-a-user-either
"""


@needs_sh
def test_entrypoint_applies_a_login_written_by_the_dashboard(tmp_path):
    conf = tmp_path / "AdGuardHome.yaml"
    conf.write_text(REALISTIC_CONF, encoding="utf-8", newline="\n")
    (tmp_path / sync.PENDING_LOGIN_NAME).write_text("", encoding="utf-8")

    sync.sync_adguard_credentials('dad "x"', "newpass123", conf_path=conf)
    _apply(conf)

    data = yaml.safe_load(conf.read_text(encoding="utf-8"))
    assert data["users"][0]["name"] == 'dad "x"'
    assert bcrypt.checkpw(b"newpass123", data["users"][0]["password"].encode())
    assert data["dns"] == {"name": "not-a-user", "password": "not-a-user-either"}
    assert data["auth_attempts"] == 5
    assert _pending_lines(conf) == []  # consumed


@needs_sh
def test_entrypoint_does_nothing_without_a_pending_login(tmp_path):
    conf = tmp_path / "AdGuardHome.yaml"
    conf.write_text(REALISTIC_CONF, encoding="utf-8", newline="\n")
    (tmp_path / sync.PENDING_LOGIN_NAME).write_text("", encoding="utf-8")
    _apply(conf)
    assert conf.read_text(encoding="utf-8") == REALISTIC_CONF


@needs_sh
@pytest.mark.parametrize("content", [
    "admin\n$2b$10$" + "a" * 53 + "\n",           # name not a JSON string
    '"admin"\nnot-a-hash\n',                        # bad hash
    '"admin"\n$2b$10$' + "a" * 53 + "; rm -rf /\n",  # trailing junk after the hash
])
def test_entrypoint_ignores_and_clears_a_malformed_pending_login(tmp_path, content):
    conf = tmp_path / "AdGuardHome.yaml"
    conf.write_text(REALISTIC_CONF, encoding="utf-8", newline="\n")
    (tmp_path / sync.PENDING_LOGIN_NAME).write_text(content, encoding="utf-8", newline="\n")

    result = _apply(conf)

    assert conf.read_text(encoding="utf-8") == REALISTIC_CONF
    assert "malformed" in result.stderr
    assert _pending_lines(conf) == []
