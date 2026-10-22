"""The Settings API (spa/steps/19-page-settings.md section 4)."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest

import adguard_client
import adguard_config_sync
import auth
import category_catalog_sync
import category_fetch
import db
import sni_router_config_sync
import stored_secrets
from api_factories import make_device, make_user
from conftest import API_ADMIN_PASSWORD, API_ADMIN_USER

needs_openssl = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")


def _setting(key, default=""):
    """The setting's real value: a stored secret is decrypted."""
    conn = db.get_conn()
    try:
        if key in stored_secrets.SECRET_SETTINGS:
            return stored_secrets.get_secret(conn, key, default)
        return db.get_setting(conn, key, default)
    finally:
        conn.close()


def _raw_setting(key):
    conn = db.get_conn()
    try:
        return db.get_setting(conn, key)
    finally:
        conn.close()


def _set(key, value):
    conn = db.get_conn()
    try:
        db.set_setting(conn, key, value)
    finally:
        conn.close()


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _notice(resp, status=200):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["notice"]


def _codes(notice):
    codes = []
    while notice:
        codes.append(notice["code"])
        notice = notice.get("followup")
    return codes


@pytest.fixture
def ca_paths(monkeypatch, tmp_path):
    import dashboard
    cert_dir = tmp_path / "ssl_cert"
    cert_dir.mkdir()
    monkeypatch.setattr(dashboard, "CA_CERT_PATH", cert_dir / "ca_cert.pem")
    monkeypatch.setattr(dashboard, "CA_KEY_PATH", cert_dir / "ca_key.pem")
    return dashboard.CA_CERT_PATH, dashboard.CA_KEY_PATH


def _cert_pair(tmp_path, name, *, is_ca=True):
    cert_path, key_path = tmp_path / f"{name}_cert.pem", tmp_path / f"{name}_key.pem"
    args = ["openssl", "req", "-new", "-newkey", "rsa:2048", "-sha256", "-days", "365", "-nodes", "-x509",
            "-keyout", str(key_path), "-out", str(cert_path), "-subj", f"/O=Test/CN={name}",
            "-addext", "basicConstraints=critical,CA:TRUE" if is_ca else "basicConstraints=critical,CA:FALSE"]
    if is_ca:
        args += ["-addext", "keyUsage=critical,keyCertSign,cRLSign"]
    subprocess.run(args, check=True, capture_output=True)
    return cert_path.read_bytes(), key_path.read_bytes()


@pytest.fixture
def quiet_sync(monkeypatch):
    """No real sni-router/AdGuard file writes; records what was pushed."""
    pushed = {"sni": [], "adguard": []}
    monkeypatch.setattr(sni_router_config_sync, "sync_sni_router_credentials",
                        lambda u, p: pushed["sni"].append((u, p)) or object())
    monkeypatch.setattr(sni_router_config_sync, "wait_for_apply", lambda written: "applied")
    monkeypatch.setattr(adguard_config_sync, "sync_adguard_credentials",
                        lambda u, p: pushed["adguard"].append((u, p)))
    return pushed


# ---- the view ----

def test_needs_a_session(api_client):
    assert api_client.get("/api/v1/settings").status_code == 401


def test_view_shape_and_defaults(signed_in):
    body = signed_in.get("/api/v1/settings").get_json()
    assert set(body) == {"security", "catalog", "filtering", "network", "household", "devices"}
    assert body["security"]["admin_username"] == API_ADMIN_USER
    assert body["filtering"]["block_page_mode"] == "terminate"
    assert body["network"]["network_sweep_interval_minutes"] == 60
    assert body["network"]["sweep_status"] == {"last_run_at": None, "host_count": 0}
    assert body["household"]["household_time_zone_unset"] is True
    assert body["household"]["household_time_zone"] == "UTC"
    assert body["devices"] == {"device_stale_days": None, "stale_devices": []}


def test_view_never_carries_a_secret(signed_in):
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_username", "optigate-api")
    _set("adguard_password", "s3cret-adguard-value")
    text = signed_in.get("/api/v1/settings").get_data(as_text=True)
    assert "s3cret-adguard-value" not in text
    assert _setting("admin_password_hash") not in text
    assert _setting("secret_key") not in text
    body = json.loads(text)
    assert body["filtering"]["adguard_configured"] is True
    assert body["filtering"]["adguard_username"] == "optigate-api"
    # The browser's own host, AdGuard's port (not the container's loopback).
    assert body["filtering"]["adguard_ui_url"] == "http://localhost:3000"


def test_rewrite_status_is_its_own_lazy_call(signed_in, monkeypatch):
    assert signed_in.get("/api/v1/settings/optigate-rewrite-status").get_json()["live"] is False
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_password", "pw")
    monkeypatch.setattr(adguard_client, "get_rewrites",
                        lambda *a, **k: [{"domain": "optigate.home", "answer": "192.168.1.200"}])
    body = signed_in.get("/api/v1/settings/optigate-rewrite-status").get_json()
    assert body == {"live": True, "status": "live -- resolves to 192.168.1.200", "host": "optigate.home"}


# ---- admin login ----

def test_new_password_keeps_this_session_and_ends_the_others(api_app, signed_in, quiet_sync):
    other = api_app.test_client()
    assert other.post("/api/v1/auth/login",
                      json={"username": API_ADMIN_USER, "password": API_ADMIN_PASSWORD}).status_code == 200
    notice = _notice(signed_in.put("/api/v1/settings/admin",
                                   json={"admin_username": API_ADMIN_USER, "admin_password": "a-new-pass"}))
    assert _codes(notice) == ["settings.admin.saved", "settings.sni.applied"]
    assert auth.verify_password("a-new-pass", _setting("admin_password_hash"))
    assert quiet_sync["sni"] == [(API_ADMIN_USER, "a-new-pass")]
    assert quiet_sync["adguard"] == []  # internal #81: AdGuard keeps its own account
    assert signed_in.get("/api/v1/meta").status_code == 200
    assert other.get("/api/v1/meta").status_code == 401


@pytest.mark.parametrize("outcome, code, level", [
    ("rejected", "settings.sni.rejected", "warning"), ("pending", "settings.sni.pending", "success"),
])
def test_sni_router_outcomes(signed_in, quiet_sync, monkeypatch, outcome, code, level):
    monkeypatch.setattr(sni_router_config_sync, "wait_for_apply", lambda written: outcome)
    notice = _notice(signed_in.put("/api/v1/settings/admin",
                                   json={"admin_username": API_ADMIN_USER, "admin_password": "x-new-pass"}))
    assert _codes(notice)[1] == code
    assert notice["level"] == level


def test_blank_password_keeps_the_hash_and_a_new_username_asks_for_it(signed_in, quiet_sync):
    before = _setting("admin_password_hash")
    resp = signed_in.put("/api/v1/settings/admin", json={"admin_username": "parent", "admin_password": ""})
    assert _codes(_notice(resp)) == ["settings.admin.saved", "settings.admin.save_password_again"]
    assert resp.get_json()["admin_username"] == "parent"
    assert _setting("admin_password_hash") == before
    assert _setting("admin_username") == "parent"
    assert quiet_sync["sni"] == []


@pytest.mark.parametrize("username, code", [
    ("", "settings.admin.username_required"), ("pa:rent", "settings.admin.username_invalid"),
    ("pa\x07rent", "settings.admin.username_invalid"),
])
def test_bad_usernames_change_nothing(signed_in, quiet_sync, username, code):
    error = _err(signed_in.put("/api/v1/settings/admin", json={"admin_username": username, "admin_password": "zz"}))
    assert (error["code"], error["field"]) == (code, "admin_username")
    assert _setting("admin_username") == API_ADMIN_USER


# ---- the CA ----

@needs_openssl
def test_ca_upload(signed_in, ca_paths, tmp_path):
    cert_path, key_path = ca_paths
    old_cert, old_key = _cert_pair(tmp_path, "old")
    cert_path.write_bytes(old_cert)
    key_path.write_bytes(old_key)

    def upload(cert, key):
        return signed_in.post("/api/v1/settings/ca-cert/upload", data={
            "ca_cert_file": (io.BytesIO(cert), "ca.crt"), "ca_key_file": (io.BytesIO(key), "ca.key")},
            content_type="multipart/form-data")

    assert _err(signed_in.post("/api/v1/settings/ca-cert/upload", data={
        "ca_cert_file": (io.BytesIO(b"x"), "ca.crt")}, content_type="multipart/form-data"))["code"] == \
        "settings.ca.pick_both"
    assert _err(upload(b"x" * 64_001, b"k"))["code"] == "settings.ca.too_large"
    assert _err(upload(b"not a cert", b"k"))["code"] == "settings.ca.not_x509"
    leaf_cert, leaf_key = _cert_pair(tmp_path, "leaf", is_ca=False)
    assert _err(upload(leaf_cert, leaf_key))["code"] == "settings.ca.not_ca"
    new_cert, new_key = _cert_pair(tmp_path, "new")
    assert _err(upload(new_cert, b"garbage"))["code"] == "settings.ca.bad_key"
    assert _err(upload(new_cert, old_key))["code"] == "settings.ca.mismatch"
    assert cert_path.read_bytes() == old_cert  # nothing written on a refusal

    notice = _notice(upload(new_cert, new_key))
    assert (notice["code"], notice["level"]) == ("settings.ca.replaced", "warning")
    assert cert_path.read_bytes() == new_cert and key_path.read_bytes() == new_key
    backups = sorted(p.name for p in cert_path.parent.iterdir() if ".bak" in p.name)
    assert len(backups) == 2
    if os.name != "nt":
        assert oct(key_path.stat().st_mode & 0o777) == "0o600"
    info = signed_in.get("/api/v1/settings").get_json()["security"]["ca_cert"]
    assert "CN=new" in info["subject"].replace(" ", "") and ":" in info["fingerprint"]


@needs_openssl
def test_ca_regenerate(signed_in, ca_paths):
    cert_path, _key_path = ca_paths
    assert _err(signed_in.post("/api/v1/settings/ca-cert/regenerate",
                               json={"ca_org": "A/B", "ca_common_name": "X"}))["code"] == "settings.ca.no_slash"
    assert _err(signed_in.post("/api/v1/settings/ca-cert/regenerate",
                               json={"ca_org": " ", "ca_common_name": "X"}))["code"] == "settings.ca.fields_required"
    notice = _notice(signed_in.post("/api/v1/settings/ca-cert/regenerate",
                                    json={"ca_org": "Home", "ca_common_name": "Home CA"}))
    assert (notice["code"], notice["level"]) == ("settings.ca.regenerated", "warning")
    assert b"BEGIN CERTIFICATE" in cert_path.read_bytes()


# ---- backup / restore ----

def _zip(config=None, **files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if config is not None:
            zf.writestr("config.json", config if isinstance(config, str) else json.dumps(config))
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


PASSPHRASE = "correct horse battery staple"
YT_KEY = "AIza" + "S3cret" * 6
ADGUARD_PW = "adguard-api-password-xyz"
FAKE_KEY_PEM = b"-----BEGIN PRIVATE KEY-----\nTm90QVJlYWxLZXk=\n-----END PRIVATE KEY-----\n"


def _upload(signed_in, url, raw, passphrase=None, **fields):
    data = {"backup_file": (io.BytesIO(raw), "b.zip"), **fields}
    if passphrase is not None:
        data["passphrase"] = passphrase
    return signed_in.post(url, data=data, content_type="multipart/form-data")


def _preview(signed_in, raw, passphrase=None):
    return _upload(signed_in, "/api/v1/settings/backup/restore/preview", raw, passphrase)


def _restore(signed_in, raw, passphrase=None):
    """Both steps, as the page does them: the preview, then the restore
    with the preview's token. A refusal at the first step is returned."""
    preview = _preview(signed_in, raw, passphrase)
    if preview.status_code != 200:
        return preview
    return _upload(signed_in, "/api/v1/settings/backup/restore", raw, passphrase,
                   preview_token=preview.get_json()["token"])


def _backup(signed_in, kind="config", passphrase="", admin_password=API_ADMIN_PASSWORD):
    return signed_in.post("/api/v1/settings/backup", json={
        "kind": kind, "passphrase": passphrase, "admin_password": admin_password})


def _full(signed_in):
    resp = _backup(signed_in, "full", PASSPHRASE)
    assert resp.status_code == 200, resp.get_json()
    return resp.data


def _config_of(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        return json.loads(zf.read("config.json"))


def _with_secrets(ca_paths):
    _set("yt_api_key", YT_KEY)
    _set("adguard_username", "optigate-api")
    _set("adguard_password", ADGUARD_PW)
    ca_paths[0].write_bytes(b"CERT")
    ca_paths[1].write_bytes(FAKE_KEY_PEM)


def _backup_events():
    conn = db.get_conn()
    try:
        return [(r["severity"], r["message"]) for r in conn.execute(
            "SELECT severity, message FROM system_events WHERE source = 'backup' ORDER BY id")]
    finally:
        conn.close()


def _assert_no_plain_secret(raw):
    """Neither the zip as stored nor any file in it shows a secret."""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        blobs = [raw] + [zf.read(name) for name in zf.namelist()]
    for blob in blobs:
        for secret in (YT_KEY.encode(), ADGUARD_PW.encode(), b"PRIVATE KEY", b"Tm90QVJlYWxLZXk"):
            assert secret not in blob


def test_a_full_backup_holds_its_secrets_only_encrypted(signed_in, ca_paths):
    _with_secrets(ca_paths)
    resp = _backup(signed_in, "full", PASSPHRASE)
    assert resp.status_code == 200 and resp.mimetype == "application/zip"
    assert "no-store" in resp.headers["Cache-Control"]
    disposition = resp.headers["Content-Disposition"]
    assert disposition.startswith("attachment; filename=optigate-backup-") and disposition.endswith("Z.zip")
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        assert sorted(zf.namelist()) == ["config.json", "secrets.enc"]
    config = _config_of(resp.data)
    assert config["format_version"] == 8
    assert config["secrets"] == {
        "included": True, "names": ["adguard_password", "adguard_username", "yt_api_key", "ca_key"]}
    assert "admin_password_hash" in config["settings"]  # a hash: needed to keep the login
    _assert_no_plain_secret(resp.data)
    assert _backup_events() == [
        ("info", f"Backup downloaded by {API_ADMIN_USER} from 127.0.0.1 (full, secrets encrypted).")]


def test_a_configuration_only_backup_has_no_secrets_at_all(signed_in, ca_paths):
    _with_secrets(ca_paths)
    resp = _backup(signed_in, "config")
    assert resp.status_code == 200
    assert "filename=optigate-config-only-" in resp.headers["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(resp.data)) as zf:
        assert zf.namelist() == ["config.json"]
    assert _config_of(resp.data)["secrets"]["included"] is False
    _assert_no_plain_secret(resp.data)
    assert _backup_events()[0][1].endswith("(configuration only, no secrets).")


def test_a_backup_needs_the_admin_password_again(signed_in, ca_paths):
    for wrong in ("", "not-it"):
        err = _err(_backup(signed_in, "config", admin_password=wrong), 403)
        assert (err["code"], err["field"]) == ("settings.backup.wrong_password", "admin_password")
    # One row: an identical error inside ten minutes is not logged twice (internal #97).
    assert _backup_events() == [("error", "Backup download refused: wrong admin password from 127.0.0.1.")]
    # Still signed in: it was the confirmation that failed, not the session.
    assert signed_in.get("/api/v1/meta").status_code == 200


def test_wrong_backup_passwords_are_rate_limited_like_the_login(signed_in, ca_paths):
    for _ in range(5):
        _err(_backup(signed_in, "config", admin_password="guess"), 403)
    resp = _backup(signed_in, "config")  # even the right one now waits
    assert _err(resp, 429)["code"] == "auth.rate_limited"
    assert resp.headers["Retry-After"] == "60"


def test_backup_refusals(signed_in, ca_paths):
    err = _err(_backup(signed_in, "full", "too short"))
    assert (err["code"], err["field"], err["params"]) == ("settings.backup.passphrase_short", "passphrase", {"count": 12})
    assert _err(_backup(signed_in, "everything", PASSPHRASE))["field"] == "kind"
    # The old plain download link is gone.
    assert signed_in.get("/api/v1/settings/backup").status_code == 405
    assert _backup_events() == []


def test_a_full_backup_restores_its_secrets_on_a_clean_install(signed_in, ca_paths, quiet_sync):
    _with_secrets(ca_paths)
    make_user("kid1")
    raw = _full(signed_in)
    _exec("DELETE FROM users")
    _exec("DELETE FROM settings WHERE key IN ('yt_api_key', 'adguard_username', 'adguard_password')")
    notice = _notice(_restore(signed_in, raw, PASSPHRASE))
    assert "settings.restore.no_secrets" not in _codes(notice)
    assert "settings.restore.unprotected" not in _codes(notice)
    assert (_setting("yt_api_key"), _setting("adguard_password")) == (YT_KEY, ADGUARD_PW)
    assert quiet_sync["adguard"] == [("optigate-api", ADGUARD_PW)]
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT username FROM users")] == ["kid1"]
    conn.close()


@needs_openssl
def test_a_full_backup_brings_back_the_same_ca_on_new_hardware(signed_in, ca_paths, tmp_path, quiet_sync):
    cert_path, key_path = ca_paths
    cert, key = _cert_pair(tmp_path, "household")
    cert_path.write_bytes(cert)
    key_path.write_bytes(key)
    raw = _full(signed_in)
    assert key not in raw
    cert_path.unlink()
    key_path.unlink()
    assert "settings.restore.ca_replaced" in _codes(_notice(_restore(signed_in, raw, PASSPHRASE)))
    assert (cert_path.read_bytes(), key_path.read_bytes()) == (cert, key)


@pytest.mark.parametrize("passphrase, code", [
    (None, "settings.restore.passphrase_required"),
    ("", "settings.restore.passphrase_required"),
    ("not the passphrase", "settings.restore.wrong_passphrase"),
])
def test_a_full_backup_does_not_restore_without_its_passphrase(signed_in, ca_paths, quiet_sync, passphrase, code):
    _with_secrets(ca_paths)
    make_user("kid1")
    raw = _full(signed_in)
    _exec("DELETE FROM users")
    _set("yt_api_key", "current-key")
    err = _err(_restore(signed_in, raw, passphrase))
    assert (err["code"], err["field"]) == (code, "passphrase")
    # Nothing was restored, not even the plain half.
    conn = db.get_conn()
    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0
    conn.close()
    assert _setting("yt_api_key") == "current-key"


def test_a_changed_secrets_file_is_refused(signed_in, ca_paths, quiet_sync):
    _with_secrets(ca_paths)
    raw = _full(signed_in)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        config, sealed = zf.read("config.json"), bytearray(zf.read("secrets.enc"))
    sealed[-1] ^= 1
    assert _err(_restore(signed_in, _zip(config.decode(), **{"secrets.enc": bytes(sealed)}), PASSPHRASE))["code"] == \
        "settings.restore.wrong_passphrase"
    assert _err(_restore(signed_in, _zip(config.decode(), **{"secrets.enc": b"junk"}), PASSPHRASE))["code"] == \
        "settings.restore.secrets_unreadable"


def test_a_configuration_only_restore_keeps_this_installs_secrets(signed_in, ca_paths, quiet_sync):
    _with_secrets(ca_paths)
    raw = _backup(signed_in, "config").data
    _set("yt_api_key", "this-install-key")
    _set("adguard_password", "this-install-pw")
    notice = _notice(_restore(signed_in, raw))
    assert _codes(notice) == ["settings.restore.done", "settings.restore.no_secrets"]
    assert notice["level"] == "success"
    assert (_setting("yt_api_key"), _setting("adguard_password")) == ("this-install-key", "this-install-pw")
    assert ca_paths[1].read_bytes() == FAKE_KEY_PEM
    assert quiet_sync == {"sni": [], "adguard": []}


def test_a_configuration_only_restore_says_when_youtube_has_no_key(signed_in, ca_paths, quiet_sync):
    _set("yt_enabled", "1")
    _set("yt_api_key", YT_KEY)
    raw = _backup(signed_in, "config").data
    _exec("DELETE FROM settings WHERE key = 'yt_api_key'")
    notice = _notice(_restore(signed_in, raw))
    assert _codes(notice)[-1] == "settings.restore.youtube_key_missing"
    assert notice["level"] == "warning"


def test_a_backup_from_before_encryption_restores_with_a_warning(signed_in, ca_paths, quiet_sync):
    config = _config_of(_backup(signed_in, "config").data)
    config["format_version"] = 6
    config["settings"]["yt_api_key"] = "old-plain-key"
    notice = _notice(_restore(signed_in, _zip(config)))
    assert "settings.restore.unprotected" in _codes(notice)
    assert "settings.restore.no_secrets" not in _codes(notice)
    assert notice["level"] == "warning"
    assert _setting("yt_api_key") == "old-plain-key"


@pytest.mark.parametrize("raw, code", [
    (b"not a zip", "settings.restore.not_zip"),
    (_zip(None, **{"other.txt": "x"}), "settings.restore.missing_config"),
    (_zip("{not json"), "settings.restore.corrupt"),
    (_zip({"format_version": 999}), "settings.restore.invalid"),
], ids=["not_zip", "missing_config", "corrupt", "invalid"])  # a zip's bytes hold the time, and parallel workers must collect the same names
def test_restore_refusals(signed_in, ca_paths, raw, code):
    assert _err(_restore(signed_in, raw))["code"] == code


def test_restore_without_a_file(signed_in, ca_paths):
    resp = signed_in.post("/api/v1/settings/backup/restore", data={}, content_type="multipart/form-data")
    assert _err(resp)["code"] == "settings.restore.no_file"


def test_restore_round_trip_keeps_the_session_when_the_login_is_the_same(signed_in, ca_paths, quiet_sync):
    make_user("kid1")
    raw = _full(signed_in)
    _exec("DELETE FROM users")
    notice = _notice(_restore(signed_in, raw, PASSPHRASE))
    assert _codes(notice) == ["settings.restore.done"]
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT username FROM users")] == ["kid1"]
    conn.close()
    assert signed_in.get("/api/v1/meta").status_code == 200


def test_restore_with_another_login_ends_every_session(signed_in, ca_paths, quiet_sync):
    config = _config_of(_backup(signed_in).data)
    config["settings"]["admin_password_hash"] = auth.hash_password("from-backup")
    notice = _notice(_restore(signed_in, _zip(config)))
    assert "settings.restore.login_changed" in _codes(notice)
    assert notice["level"] == "warning"
    assert signed_in.get("/api/v1/meta").status_code == 401


@needs_openssl
def test_restore_with_the_same_ca_says_unchanged(signed_in, ca_paths, tmp_path, quiet_sync):
    cert_path, key_path = ca_paths
    cert, key = _cert_pair(tmp_path, "same")
    cert_path.write_bytes(cert)
    key_path.write_bytes(key)
    raw = _full(signed_in)
    assert _codes(_notice(_restore(signed_in, raw, PASSPHRASE))) == [
        "settings.restore.done", "settings.restore.ca_unchanged"]
    assert not [p for p in cert_path.parent.iterdir() if ".bak" in p.name]


# ---- filtering, AdGuard, catalog ----

def test_filtering_saves_together_and_fails_safe(signed_in):
    assert _err(signed_in.put("/api/v1/settings/filtering", json={
        "adguard_url": "http://x:3000", "safesearch_enabled": True, "block_page_mode": "open"}))["code"] == \
        "settings.filtering.bad_mode"
    assert _setting("adguard_url") == ""
    assert _notice(signed_in.put("/api/v1/settings/filtering", json={
        "adguard_url": " http://127.0.0.1:3000 ", "safesearch_enabled": True, "block_page_mode": "redirect",
    }))["code"] == "settings.filtering.saved"
    assert (_setting("adguard_url"), _setting("safesearch_enabled"), _setting("block_page_mode")) == (
        "http://127.0.0.1:3000", "1", "redirect")


def test_adguard_refresh(signed_in, monkeypatch):
    assert _err(signed_in.post("/api/v1/settings/adguard/refresh"))["code"] == "settings.adguard.not_configured"
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_password", "pw")
    monkeypatch.setattr(adguard_client, "refresh_filters", lambda *a: 3)
    notice = _notice(signed_in.post("/api/v1/settings/adguard/refresh"))
    # No DASHBOARD_URL here, so the rewrite note says why it isn't active.
    assert _codes(notice) == ["settings.adguard.refreshed", "settings.adguard.rewrite_problem"]
    assert notice["params"] == {"count": 3}

    def boom(*a):
        raise adguard_client.AdGuardError("connection refused")

    monkeypatch.setattr(adguard_client, "refresh_filters", boom)
    error = _err(signed_in.post("/api/v1/settings/adguard/refresh"), 502)
    assert error["code"] == "settings.adguard.unreachable" and "connection refused" in error["text"]


def test_catalog(signed_in, monkeypatch):
    assert _notice(signed_in.put("/api/v1/settings/category-catalog",
                                 json={"show_region_specific_categories": True}))["code"] == "settings.catalog.saved"
    assert _setting("show_region_specific_categories") == "1"
    monkeypatch.setattr(category_catalog_sync, "sync_category_catalog", lambda conn: 412)
    assert _notice(signed_in.post("/api/v1/settings/category-catalog/refresh"))["params"] == {"count": 412}

    def boom(conn):
        raise category_fetch.CategoryFetchError("timed out")

    monkeypatch.setattr(category_catalog_sync, "sync_category_catalog", boom)
    assert _err(signed_in.post("/api/v1/settings/category-catalog/refresh"), 502)["code"] == \
        "settings.catalog.unreachable"


# ---- network ----

def _network(signed_in, **over):
    body = {"local_network": "192.168.1.0/24", "network_sweep_enabled": True, "network_sweep_interval_minutes": 30,
            "arp_stall_detector_enabled": True, "snat_enabled": False, **over}
    return signed_in.put("/api/v1/settings/network", json=body)


def test_network_canonicalises(signed_in):
    notice = _notice(_network(signed_in, local_network="192.168.1.200, 10.0.0.0/255.0.0.0 192.168.1.200",
                              snat_enabled=True))
    assert (notice["code"], notice["params"]) == ("settings.network.saved", {"count": 30})
    assert _setting("local_network") == "192.168.1.200/32 10.0.0.0/8"
    assert (_setting("snat_enabled"), _setting("network_sweep_interval_minutes")) == ("1", "30")


@pytest.mark.parametrize("over, code, field", [
    ({"local_network": "192.168.1.0/24,nope"}, "settings.network.bad_network", "local_network"),
    ({"local_network": "fd00::/8"}, "settings.network.ipv6", "local_network"),
    ({"network_sweep_interval_minutes": 0}, "settings.network.bad_interval", "network_sweep_interval_minutes"),
    ({"network_sweep_interval_minutes": "ten"}, "settings.network.bad_interval", "network_sweep_interval_minutes"),
])
def test_network_refusals_save_nothing(signed_in, over, code, field):
    _set("local_network", "10.1.0.0/16")
    error = _err(_network(signed_in, snat_enabled=True, **over))
    assert (error["code"], error["field"]) == (code, field)
    assert (_setting("local_network"), _setting("snat_enabled", "0")) == ("10.1.0.0/16", "0")


def test_network_messages(signed_in):
    assert _notice(_network(signed_in, local_network=""))["code"] == "settings.network.saved_no_lan"
    assert _notice(_network(signed_in, network_sweep_enabled=False))["code"] == "settings.network.saved_sweep_off"


def test_run_sweep(signed_in):
    notice = _notice(signed_in.post("/api/v1/settings/network-sweep/run"))
    assert (notice["code"], notice["level"]) == ("settings.sweep.queued_not_running", "warning")
    assert _setting("network_sweep_run_now_requested_at")


# ---- household ----

def test_household(signed_in, monkeypatch):
    error = _err(signed_in.put("/api/v1/settings/household",
                               json={"household_time_zone": "Mars/Base", "optigate_hostname_prefix": ""}))
    assert (error["code"], error["field"]) == ("settings.household.bad_zone", "household_time_zone")
    error = _err(signed_in.put("/api/v1/settings/household",
                               json={"household_time_zone": "UTC", "optigate_hostname_prefix": "my.box"}))
    assert error["code"] == "settings.household.bad_prefix"
    assert _setting("household_time_zone") == ""
    notice = _notice(signed_in.put("/api/v1/settings/household",
                                   json={"household_time_zone": "America/New_York", "optigate_hostname_prefix": ""}))
    # Blank -> the default prefix; no DASHBOARD_URL, so it isn't live yet.
    assert notice["code"] == "settings.household.saved_pending"
    assert notice["params"]["host"] == "optigate.home"
    assert (_setting("household_time_zone"), _setting("optigate_hostname_prefix")) == ("America/New_York",
                                                                                         "optigate")
    import optigate_rewrite
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_password", "pw")
    monkeypatch.setattr(optigate_rewrite, "sync_optigate_rewrite", lambda *a, **k: None)
    notice = _notice(signed_in.put("/api/v1/settings/household",
                                   json={"household_time_zone": "UTC", "optigate_hostname_prefix": "Gate-1"}))
    # Squid reads the block page's address when the proxy starts (internal #209).
    assert (notice["code"], notice["params"]) == ("settings.household.saved_renamed", {"host": "gate-1.home"})
    notice = _notice(signed_in.put("/api/v1/settings/household",
                                   json={"household_time_zone": "UTC", "optigate_hostname_prefix": "gate-1"}))
    assert (notice["code"], notice["params"]) == ("settings.household.saved_live", {"host": "gate-1.home"})


# ---- devices & data ----

def test_stale_days_and_cleanup(signed_in):
    assert _err(signed_in.post("/api/v1/devices/cleanup-stale"))["code"] == "settings.stale.no_threshold"
    assert _err(signed_in.put("/api/v1/settings/device-stale-days", json={"device_stale_days": 0}))["code"] == \
        "settings.stale.invalid"
    assert _notice(signed_in.put("/api/v1/settings/device-stale-days",
                                 json={"device_stale_days": 30}))["code"] == "settings.stale.saved"
    assert _notice(signed_in.post("/api/v1/devices/cleanup-stale"))["code"] == "settings.stale.nothing"
    old = make_device("aa:bb:cc:dd:ee:01", label="Old tablet")
    make_device("aa:bb:cc:dd:ee:02")  # never seen: never "stale"
    fresh = make_device("aa:bb:cc:dd:ee:03")
    for mac, ago in (("aa:bb:cc:dd:ee:01", 90), ("aa:bb:cc:dd:ee:03", 1)):
        _exec("INSERT INTO device_bindings (mac_address, ipv4_address, first_seen_at, last_seen_at, source) "
              "VALUES (?, ?, ?, ?, 'snapshot')", (mac, f"192.168.1.{ago}", db.iso_secs_ago(ago * 86400),
                                                  db.iso_secs_ago(ago * 86400)))
    view = signed_in.get("/api/v1/settings").get_json()["devices"]
    assert view["device_stale_days"] == 30
    assert [(d["id"], d["label"], d["assignment"]) for d in view["stale_devices"]] == [
        (old, "Old tablet", {"kind": "none"})]
    notice = _notice(signed_in.post("/api/v1/devices/cleanup-stale"))
    assert (notice["code"], notice["params"]) == ("settings.stale.cleaned", {"count": 1})
    conn = db.get_conn()
    remaining = {r[0] for r in conn.execute("SELECT id FROM devices")}
    conn.close()
    assert old not in remaining and fresh in remaining
    assert _notice(signed_in.put("/api/v1/settings/device-stale-days",
                                 json={"device_stale_days": None}))["code"] == "settings.stale.off"


# ---- the remaining legacy rules (parity, the internal planning notes) ----

@pytest.mark.parametrize("error, expected", [
    (adguard_client.AdGuardError("connection refused"), "couldn't check -- AdGuard isn't reachable right now"),
    (adguard_client.AdGuardError("HTTP 401", status_code=401), "couldn't check -- AdGuard rejected this login"),
])
def test_rewrite_status_says_why_it_couldnt_check(signed_in, monkeypatch, error, expected):
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_password", "pw")

    def fail(*a, **k):
        raise error

    monkeypatch.setattr(adguard_client, "get_rewrites", fail)
    body = signed_in.get("/api/v1/settings/optigate-rewrite-status").get_json()
    assert body["live"] is False and body["status"].startswith(expected)


def test_rewrite_status_not_active_until_pushed(signed_in, monkeypatch):
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_password", "pw")
    monkeypatch.setattr(adguard_client, "get_rewrites", lambda *a, **k: [])
    assert signed_in.get("/api/v1/settings/optigate-rewrite-status").get_json()["status"] == \
        "not active yet -- click Save below to push it"


def test_adguard_link_uses_the_configured_port(signed_in):
    _set("adguard_url", "http://127.0.0.1:4000")
    assert signed_in.get("/api/v1/settings").get_json()["filtering"]["adguard_ui_url"] == "http://localhost:4000"


def test_admin_save_never_touches_adguard_and_skips_syncs_without_a_password(signed_in, quiet_sync):
    _notice(signed_in.put("/api/v1/settings/admin", json={"admin_username": API_ADMIN_USER, "admin_password": ""}))
    assert quiet_sync == {"sni": [], "adguard": []}
    long_pw = "\u00e9" * 50  # PBKDF2 has no 72-byte limit (internal #117)
    _notice(signed_in.put("/api/v1/settings/admin", json={"admin_username": API_ADMIN_USER, "admin_password": long_pw}))
    assert auth.verify_password(long_pw, _setting("admin_password_hash"))
    assert quiet_sync["adguard"] == []


def test_a_failed_sni_router_sync_still_saves(signed_in, quiet_sync, monkeypatch):
    def boom(u, p):
        raise sni_router_config_sync.SniRouterConfigSyncError("read-only file system")

    monkeypatch.setattr(sni_router_config_sync, "sync_sni_router_credentials", boom)
    notice = _notice(signed_in.put("/api/v1/settings/admin",
                                   json={"admin_username": API_ADMIN_USER, "admin_password": "next-pass"}))
    assert _codes(notice) == ["settings.admin.saved", "settings.sni.failed"]
    assert notice["followup"]["params"] == {"detail": "read-only file system"}
    assert auth.verify_password("next-pass", _setting("admin_password_hash"))


def test_admin_save_commits_before_waiting_for_sni_router(signed_in, quiet_sync, monkeypatch):
    seen = {}

    def wait(written):
        other = db.get_conn()
        other.execute("PRAGMA busy_timeout = 0")
        other.execute("BEGIN IMMEDIATE")  # "database is locked" if the save still held it
        other.rollback()
        seen["hash"] = db.get_setting(other, "admin_password_hash")
        other.close()
        return "applied"

    monkeypatch.setattr(sni_router_config_sync, "wait_for_apply", wait)
    _notice(signed_in.put("/api/v1/settings/admin", json={"admin_username": API_ADMIN_USER, "admin_password": "p-123"}))
    assert auth.verify_password("p-123", seen["hash"])


def _config_with(signed_in, **settings):
    """A backup from before internal #176, whose config carried credentials."""
    config = _config_of(_backup(signed_in).data)
    config["format_version"] = 6
    config["settings"].update(settings)
    return _zip(config)


def test_restore_pushes_changed_adguard_credentials_only_to_adguard(signed_in, ca_paths, quiet_sync):
    notice = _notice(_restore(signed_in, _config_with(signed_in, adguard_username="restored",
                                                      adguard_password="restored-pw")))
    assert "settings.adguard.sync_pending" in _codes(notice)
    assert quiet_sync == {"sni": [], "adguard": [("restored", "restored-pw")]}


def test_restore_with_unchanged_credentials_does_not_sync(signed_in, ca_paths, quiet_sync):
    _set("adguard_username", "same")
    _set("adguard_password", "same-pw")
    _notice(_restore(signed_in, _full(signed_in), PASSPHRASE))
    assert quiet_sync == {"sni": [], "adguard": []}


def test_restore_switches_an_adguard_password_equal_to_the_admin_password(signed_in, ca_paths, quiet_sync):
    """internal #81: an older backup may carry the admin password as AdGuard's."""
    notice = _notice(_restore(signed_in, _config_with(signed_in, adguard_username=API_ADMIN_USER,
                                                      adguard_password=API_ADMIN_PASSWORD)))
    assert "settings.adguard.switched" in _codes(notice)
    assert _setting("adguard_username") == "optigate-api"
    assert _setting("adguard_password") != API_ADMIN_PASSWORD


def test_the_account_switch_changes_nothing_if_adguard_cant_take_it(signed_in, ca_paths, monkeypatch):
    from services import settings as settings_service

    def refuse(u, p):
        raise adguard_config_sync.AdGuardConfigSyncError("adguard container predates this version")

    monkeypatch.setattr(adguard_config_sync, "sync_adguard_credentials", refuse)
    _set("adguard_password", API_ADMIN_PASSWORD)
    conn = db.get_conn()
    try:
        assert settings_service.ensure_separate_adguard_account(conn) is None
    finally:
        conn.close()
    assert _setting("adguard_password") == API_ADMIN_PASSWORD


@needs_openssl
def test_restore_with_a_bad_ca_restores_the_rest(signed_in, ca_paths, tmp_path, quiet_sync):
    cert, _key = _cert_pair(tmp_path, "one")
    _other_cert, other_key = _cert_pair(tmp_path, "two")
    make_user("kid1")
    config = _config_of(_backup(signed_in).data)
    _exec("DELETE FROM users")
    notice = _notice(_restore(signed_in, _zip(config, **{"ca_cert.pem": cert, "ca_key.pem": other_key})))
    assert "settings.restore.ca_invalid" in _codes(notice)
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT username FROM users")] == ["kid1"]
    conn.close()
    assert not ca_paths[0].exists()


# ---- stored secrets and first-run passwords at start-up (internal #176) ----

def _service_conn():
    from services import settings as settings_service
    return settings_service, db.get_conn()


def test_start_up_encrypts_secrets_left_in_plain_text(signed_in):
    _set("adguard_password", "from-before")
    _set("yt_api_key", YT_KEY)
    settings_service, conn = _service_conn()
    try:
        assert settings_service.encrypt_stored_secrets(conn) == ["adguard_password", "yt_api_key"]
        assert settings_service.encrypt_stored_secrets(conn) == []
    finally:
        conn.close()
    assert _raw_setting("adguard_password").startswith("enc:v1:") and _raw_setting("yt_api_key").startswith("enc:v1:")
    assert (_setting("adguard_password"), _setting("yt_api_key")) == ("from-before", YT_KEY)


def test_start_up_leaves_them_for_a_running_controller_that_may_be_older(signed_in, monkeypatch):
    """An image from before this change can only read plain text; the
    controller converts them at its own start."""
    _set("adguard_password", "from-before")
    settings_service, conn = _service_conn()
    monkeypatch.setattr(settings_service.health, "interception_controller_is_up", lambda c: True)
    try:
        assert settings_service.encrypt_stored_secrets(conn) == []
    finally:
        conn.close()
    assert _raw_setting("adguard_password") == "from-before"


def test_the_view_still_knows_adguard_is_configured_and_shows_no_secret(signed_in):
    _set("adguard_url", "http://127.0.0.1:3000")
    conn = db.get_conn()
    stored_secrets.set_secret(conn, "adguard_password", ADGUARD_PW)
    conn.close()
    body = signed_in.get("/api/v1/settings")
    assert body.get_json()["filtering"]["adguard_configured"] is True
    text = body.get_data(as_text=True)
    assert ADGUARD_PW not in text and "enc:v1:" not in text


@pytest.mark.parametrize("status, handed", [(401, True), (500, False), (None, False)])
def test_a_login_adguard_rejects_is_handed_over_again(signed_in, quiet_sync, monkeypatch, status, handed):
    """A reset AdGuard makes up its own login; no copy of OptiGate's is left
    in .env for it to pick up."""
    _set("adguard_url", "http://127.0.0.1:3000")
    _set("adguard_username", "optigate-api")
    _set("adguard_password", ADGUARD_PW)

    def answer(url, username, password):
        assert (username, password) == ("optigate-api", ADGUARD_PW)
        if status:
            raise adguard_client.AdGuardError("nope", status_code=status)
        return {}

    monkeypatch.setattr(adguard_client, "get_filters_status", answer)
    settings_service, conn = _service_conn()
    try:
        assert settings_service.rehand_adguard_login_if_rejected(conn) is handed
    finally:
        conn.close()
    assert quiet_sync["adguard"] == ([("optigate-api", ADGUARD_PW)] if handed else [])


def test_nothing_is_handed_over_without_a_stored_login(signed_in, quiet_sync, monkeypatch):
    monkeypatch.setattr(adguard_client, "get_filters_status", lambda *a: pytest.fail("no call"))
    settings_service, conn = _service_conn()
    try:
        assert settings_service.rehand_adguard_login_if_rejected(conn) is False
    finally:
        conn.close()


def test_leftover_first_run_passwords_are_named_once_they_are_no_longer_needed(signed_in):
    settings_service, conn = _service_conn()
    try:
        env = {"DASHBOARD_PASSWORD": "x", "ADGUARD_PASSWORD": "y"}
        # The AdGuard one is still needed until the dashboard has its copy.
        conn.execute("DELETE FROM settings WHERE key = 'adguard_password'")
        assert settings_service.leftover_first_run_passwords(conn, env) == ["DASHBOARD_PASSWORD"]
        stored_secrets.set_secret(conn, "adguard_password", "y")
        assert settings_service.leftover_first_run_passwords(conn, env) == ["DASHBOARD_PASSWORD", "ADGUARD_PASSWORD"]
        assert settings_service.leftover_first_run_passwords(conn, {"DASHBOARD_PASSWORD": ""}) == []
        # Before the first start has stored the admin login, both are needed.
        conn.execute("DELETE FROM settings WHERE key = 'admin_password_hash'")
        assert settings_service.leftover_first_run_passwords(conn, env) == []
    finally:
        conn.close()


# ---- restore in two steps: the preview of switch changes, then Agree (internal #172) ----

def _crunchyroll(enabled, *user_ids):
    import integration_switch
    conn = db.get_conn()
    try:
        with db.transaction(conn):
            integration_switch.set_enabled(conn, "crunchyroll", enabled)
            for user_id in user_ids:
                integration_switch.set_person(conn, "crunchyroll", user_id, True)
    finally:
        conn.close()


def _count(sql):
    conn = db.get_conn()
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_the_preview_lists_the_switches_a_restore_will_flip_and_changes_nothing(signed_in, ca_paths, quiet_sync):
    alex = make_user("alex", display_name="Alex")
    _crunchyroll(True, alex)
    raw = _backup(signed_in).data
    _crunchyroll(False)
    _exec("DELETE FROM integration_people")

    body = _preview(signed_in, raw).get_json()

    assert body["format_version"] == 8 and body["carries_switches"] is True
    assert body["changes"] == [
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": None},
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": "Alex"},
    ]
    assert len(body["token"]) == 64
    # Nothing happened yet.
    assert _raw_setting("crunchyroll_enabled") == "0"
    assert _count("SELECT COUNT(*) FROM integration_people") == 0

    # Agreeing applies exactly that, and the Events page says who switched it.
    notice = _notice(_upload(signed_in, "/api/v1/settings/backup/restore", raw, preview_token=body["token"]))
    assert _codes(notice)[0] == "settings.restore.done"
    assert _raw_setting("crunchyroll_enabled") == "1"
    assert _count("SELECT COUNT(*) FROM integration_people") == 1
    assert _count("SELECT COUNT(*) FROM system_events WHERE source = 'integrations' "
                  "AND message = 'Crunchyroll integration switched on by a restored backup.'") == 1
    # The same file again flips nothing, and logs nothing more.
    assert _preview(signed_in, raw).get_json()["changes"] == []
    _restore(signed_in, raw)
    assert _count("SELECT COUNT(*) FROM system_events WHERE message LIKE '%by a restored backup.'") == 1


def test_the_preview_says_when_a_backup_is_from_before_switches_were_saved(signed_in, ca_paths, quiet_sync):
    make_user("alex", display_name="Alex")
    _crunchyroll(True)
    config = _config_of(_backup(signed_in).data)
    config["format_version"] = 7
    del config["integration_people"], config["integration_stash"], config["settings"]["crunchyroll_enabled"]
    _crunchyroll(False)
    body = _preview(signed_in, _zip(config)).get_json()
    assert body["format_version"] == 7 and body["carries_switches"] is False
    # It holds Crunchyroll's rows, so it turns it on, for everyone.
    assert [(c["person"], c["enabled"]) for c in body["changes"]] == [(None, True), ("Alex", True)]


def test_a_full_backup_needs_its_passphrase_for_the_preview(signed_in, ca_paths, quiet_sync):
    _with_secrets(ca_paths)
    raw = _full(signed_in)
    assert _err(_preview(signed_in, raw))["code"] == "settings.restore.passphrase_required"
    assert _err(_preview(signed_in, raw, "not the passphrase"))["code"] == "settings.restore.wrong_passphrase"
    assert _preview(signed_in, raw, PASSPHRASE).get_json()["changes"] == []


def test_the_api_does_not_restore_without_an_agreed_preview(signed_in, ca_paths, quiet_sync):
    make_user("kid1")
    raw = _backup(signed_in).data
    _exec("DELETE FROM users")
    resp = _upload(signed_in, "/api/v1/settings/backup/restore", raw)
    assert _err(resp)["code"] == "settings.restore.preview_required"
    assert _count("SELECT COUNT(*) FROM users") == 0


def test_a_restore_is_refused_when_it_would_no_longer_do_what_was_agreed(signed_in, ca_paths, quiet_sync):
    make_user("kid1")
    _crunchyroll(True)
    raw = _backup(signed_in).data
    token = _preview(signed_in, raw).get_json()["token"]  # agreed: no switch changes
    _crunchyroll(False)  # ...then someone turns it off

    resp = _upload(signed_in, "/api/v1/settings/backup/restore", raw, preview_token=token)
    assert _err(resp, 409)["code"] == "settings.restore.preview_changed"
    assert _raw_setting("crunchyroll_enabled") == "0"

    # A token is for one file: another backup can't be restored with it.
    _crunchyroll(True)
    make_user("kid2")
    other = _backup(signed_in).data
    resp = _upload(signed_in, "/api/v1/settings/backup/restore", other, preview_token=token)
    assert _err(resp, 409)["code"] == "settings.restore.preview_changed"
