"""dashboard/sni_router_config_sync.py: writes sni-router's own HAProxy
stats-page credential as a `userlist` block holding a bcrypt hash in
single quotes (internal #56), since HAProxy has no REST API of its own to
update auth credentials live.

A `userlist` block, not a bare `stats auth user:pass` line -- see the
module's own docstring for why the original bare-line design crash-
looped `sni-router` live in production the first time a real credential
was ever written (HAProxy doesn't carry a frontend's section context
across a file boundary the way a single multi-line file would).
"""
from __future__ import annotations

import os
import re

import bcrypt
import pytest

import sni_router_config_sync as sync

LINE = re.compile(r"^    user '(?P<user>[^']*)' password '(?P<hash>\$2[aby]\$\d\d\$[./A-Za-z0-9]{53})'$")


def _written(path):
    header, user_line = path.read_text(encoding="utf-8").splitlines()
    assert header == "userlist sni_router_stats_users"
    m = LINE.match(user_line)
    assert m, user_line
    return m.group("user"), m.group("hash")


def test_sync_writes_a_single_quoted_bcrypt_hash(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    sync.sync_sni_router_credentials("admin", "newpass123", path=str(path))
    user, hashed = _written(path)
    assert user == "admin"
    assert bcrypt.checkpw(b"newpass123", hashed.encode())
    assert "newpass123" not in path.read_text(encoding="utf-8")


def test_a_dollar_sign_in_the_password_is_safe(tmp_path):
    """internal #56: inside HAProxy double quotes `$` is expanded, so
    `Summer2026$` crash-looped sni-router and `Pa$word` became `Pa`."""
    path = tmp_path / "stats-auth.cfg"
    for pw in ("Summer2026$", "Pa$word", "$1$!"):
        sync.sync_sni_router_credentials("admin", pw, path=str(path))
        _, hashed = _written(path)
        assert bcrypt.checkpw(pw.encode(), hashed.encode())


def test_sync_overwrites_an_old_plaintext_file(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    path.write_text('userlist sni_router_stats_users\n    user "admin" insecure-password "oldpass"\n', encoding="utf-8")
    sync.sync_sni_router_credentials("admin", "newpass123", path=str(path))
    assert "insecure-password" not in path.read_text(encoding="utf-8")
    assert bcrypt.checkpw(b"newpass123", _written(path)[1].encode())


def test_sync_leaves_no_tmp_file_behind(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    sync.sync_sni_router_credentials("admin", "newpass123", path=str(path))
    assert not (tmp_path / "stats-auth.cfg.tmp").exists()


def test_quotes_backslashes_colons_spaces_and_hashes_in_the_password_are_fine(tmp_path):
    """Only the hash goes in the file, so any password character works."""
    path = tmp_path / "stats-auth.cfg"
    pw = "a'b\"c\\d:e f#g"
    sync.sync_sni_router_credentials("ad:min", pw, path=str(path))
    user, hashed = _written(path)
    assert user == "ad:min" and bcrypt.checkpw(pw.encode(), hashed.encode())


def test_sync_rejects_a_single_quote_in_the_username(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    with pytest.raises(sync.SniRouterConfigSyncError, match="single quote"):
        sync.sync_sni_router_credentials("o'neil", "newpass123", path=str(path))
    assert not path.exists()


def test_sync_rejects_a_password_bcrypt_cannot_hash(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    with pytest.raises(sync.SniRouterConfigSyncError, match="72-byte"):
        sync.sync_sni_router_credentials("admin", "x" * 73, path=str(path))
    assert not path.exists()


def test_sync_raises_sni_router_config_sync_error_when_directory_does_not_exist(tmp_path):
    missing_dir_path = tmp_path / "does" / "not" / "exist" / "stats-auth.cfg"
    with pytest.raises(sync.SniRouterConfigSyncError):
        sync.sync_sni_router_credentials("admin", "newpass123", path=str(missing_dir_path))


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_the_credentials_file_is_written_owner_only(tmp_path):
    """internal #67: kept owner-only even though it now holds only a hash."""
    path = tmp_path / "stats-auth.cfg"
    sync.sync_sni_router_credentials("admin", "pw", path=str(path))
    assert path.stat().st_mode & 0o777 == 0o600


# ---- internal #132: sni-router applies a saved login by itself ----

def test_sync_returns_the_sha256_of_what_it_wrote(tmp_path):
    import hashlib
    path = tmp_path / "stats-auth.cfg"
    written = sync.sync_sni_router_credentials("admin", "pw", path=str(path))
    assert written == hashlib.sha256(path.read_bytes()).hexdigest()


def test_sync_writes_unix_line_endings_whatever_the_platform(tmp_path):
    path = tmp_path / "stats-auth.cfg"
    sync.sync_sni_router_credentials("admin", "pw", path=str(path))
    assert b"\r" not in path.read_bytes()


@pytest.mark.parametrize("line, expected", [
    ("applied abc 2026-09-28T18:00:00Z \n", {"state": "applied", "sha256": "abc", "at": "2026-09-28T18:00:00Z", "detail": ""}),
    ("rejected abc 2026-09-28T18:00:00Z HAProxy rejected the file\n",
     {"state": "rejected", "sha256": "abc", "at": "2026-09-28T18:00:00Z", "detail": "HAProxy rejected the file"}),
    ("garbage\n", None),
    ("unknown abc 2026-09-28T18:00:00Z\n", None),
    ("", None),
])
def test_read_status_parses_the_watcher_line(tmp_path, line, expected):
    path = tmp_path / "stats-auth.status"
    path.write_text(line, encoding="utf-8")
    assert sync.read_status(str(path)) == expected


def test_read_status_is_none_without_a_file(tmp_path):
    assert sync.read_status(str(tmp_path / "missing.status")) is None


@pytest.mark.parametrize("state", ["applied", "rejected"])
def test_wait_for_apply_returns_the_outcome_for_this_file(tmp_path, state):
    path = tmp_path / "stats-auth.status"
    path.write_text(f"{state} abc123 2026-09-28T18:00:00Z\n", encoding="utf-8")
    assert sync.wait_for_apply("abc123", timeout=1, path=str(path), poll=0.01) == state


def test_wait_for_apply_ignores_an_outcome_for_an_older_file(tmp_path):
    path = tmp_path / "stats-auth.status"
    path.write_text("applied older 2026-09-28T18:00:00Z\n", encoding="utf-8")
    assert sync.wait_for_apply("newer", timeout=0.05, path=str(path), poll=0.01) == "pending"


def test_wait_for_apply_does_not_wait_without_an_sni_router_volume(tmp_path):
    import time
    started = time.monotonic()
    assert sync.wait_for_apply("abc", timeout=5, path=str(tmp_path / "absent" / "stats-auth.status")) == "pending"
    assert time.monotonic() - started < 1
