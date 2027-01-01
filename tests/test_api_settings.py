"""The Settings API (the internal planning notes section 4)."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import zipfile
from datetime import datetime, timezone

import pytest

import auth
import backup
import category_catalog_sync
import category_fetch
import db
import dns_layout
import safesearch_table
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


# ---- the view ----

def test_needs_a_session(api_client):
    assert api_client.get("/api/v1/settings").status_code == 401


def test_view_shape_and_defaults(signed_in):
    body = signed_in.get("/api/v1/settings").get_json()
    assert set(body) == {"security", "catalog", "filtering", "resolver", "protections", "network", "household",
                         "devices"}
    assert body["security"]["admin_username"] == API_ADMIN_USER
    assert body["filtering"]["block_page_mode"] == "terminate"
    assert body["network"]["network_sweep_interval_minutes"] == 60
    assert body["network"]["sweep_status"] == {"last_run_at": None, "host_count": 0}
    assert body["household"]["household_time_zone_unset"] is True
    assert body["household"]["household_time_zone"] == "UTC"
    assert body["devices"] == {"device_stale_days": None, "stale_devices": []}
    assert (body["resolver"]["mode"], body["resolver"]["preset"]) == ("forward", "quad9")
    assert [preset["id"] for preset in body["resolver"]["presets"]] == ["quad9", "cloudflare", "google"]
    assert body["protections"] == {"aaaa_filter": True, "rebinding": True, "rebinding_allowed": []}


def test_view_never_carries_a_secret(signed_in):
    text = signed_in.get("/api/v1/settings").get_data(as_text=True)
    assert _setting("admin_password_hash") not in text
    assert not any(key.startswith("adguard") for key in json.loads(text)["filtering"])


def _dns_server_running(monkeypatch, tmp_path, *, controller_up=True):
    """A fresh status.json whose policy is the one the controller recorded,
    in a temp optigate_dns folder, and the controller up or not."""
    from services import dns_health, health
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path))
    monkeypatch.setattr(health, "interception_controller_is_up", lambda conn: controller_up)
    _set(dns_layout.POLICY_VERSION_SETTING, "a" * 64)
    (tmp_path / dns_layout.STATUS_FILE).write_text(json.dumps({
        "schema": 1, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "policy_version": "a" * 64, "policy_error": None,
    }), encoding="utf-8")


def test_rewrite_status_comes_from_dashboard_url_and_the_dns_server(signed_in, monkeypatch, tmp_path):
    url = "/api/v1/settings/optigate-rewrite-status"
    assert signed_in.get(url).get_json() == {"status": "no_dashboard_url", "host": "optigate.home", "address": None}

    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    from services import dns_health
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path))  # no status.json: the DNS App isn't reporting
    assert signed_in.get(url).get_json()["status"] == "dns_down"

    _dns_server_running(monkeypatch, tmp_path)
    assert signed_in.get(url).get_json() == {"status": "live", "host": "optigate.home", "address": "192.168.1.200"}

    _dns_server_running(monkeypatch, tmp_path, controller_up=False)
    assert signed_in.get(url).get_json()["status"] == "dns_down"


# ---- admin login ----

def test_new_password_keeps_this_session_and_ends_the_others(api_app, signed_in):
    other = api_app.test_client()
    assert other.post("/api/v1/auth/login",
                      json={"username": API_ADMIN_USER, "password": API_ADMIN_PASSWORD}).status_code == 200
    notice = _notice(_save_admin(signed_in, admin_username=API_ADMIN_USER, admin_password="a-new-pass"))
    assert _codes(notice) == ["settings.admin.saved"]
    assert auth.verify_password("a-new-pass", _setting("admin_password_hash"))
    assert signed_in.get("/api/v1/meta").status_code == 200
    assert other.get("/api/v1/meta").status_code == 401


def test_blank_password_keeps_the_hash(signed_in):
    before = _setting("admin_password_hash")
    resp = _save_admin(signed_in, admin_username="parent", admin_password="")
    assert _codes(_notice(resp)) == ["settings.admin.saved"]
    assert resp.get_json()["admin_username"] == "parent"
    assert _setting("admin_password_hash") == before
    assert _setting("admin_username") == "parent"


@pytest.mark.parametrize("username, code", [
    ("", "settings.admin.username_required"), ("pa:rent", "settings.admin.username_invalid"),
    ("pa\x07rent", "settings.admin.username_invalid"),
])
def test_bad_usernames_change_nothing(signed_in, username, code):
    error = _err(_save_admin(signed_in, admin_username=username, admin_password="zz"))
    assert (error["code"], error["field"]) == (code, "admin_username")
    assert _setting("admin_username") == API_ADMIN_USER


@pytest.mark.parametrize("current", ["", "not-the-password"], ids=["missing", "wrong"])
def test_a_session_alone_cannot_change_the_admin_login_gh463(signed_in, current):
    before = _setting("admin_password_hash")

    resp = signed_in.put("/api/v1/settings/admin", json={
        "current_password": current, "admin_username": "taken-over", "admin_password": "attacker-pass"})

    assert resp.status_code == 403
    assert (resp.get_json()["error"]["code"], resp.get_json()["error"]["field"]) == (
        "settings.admin.wrong_password", "current_password")
    assert (_setting("admin_username"), _setting("admin_password_hash")) == (API_ADMIN_USER, before)
    conn = db.get_conn()
    assert conn.execute(
        "SELECT COUNT(*) FROM system_events WHERE source = 'settings' AND message LIKE 'Admin login change refused%'"
    ).fetchone()[0] == 1


# ---- the CA ----

def _upload_ca(client, cert, key, password=API_ADMIN_PASSWORD):
    return client.post("/api/v1/settings/ca-cert/upload", data={
        "ca_cert_file": (io.BytesIO(cert), "ca.crt"), "ca_key_file": (io.BytesIO(key), "ca.key"),
        "admin_password": password}, content_type="multipart/form-data")


def _regenerate_ca(client, org, common_name, password=API_ADMIN_PASSWORD):
    return client.post("/api/v1/settings/ca-cert/regenerate",
                       json={"ca_org": org, "ca_common_name": common_name, "admin_password": password})


def _ca_refusals() -> int:
    return db.get_conn().execute(
        "SELECT COUNT(*) FROM system_events WHERE source = 'settings' AND message LIKE 'CA certificate change refused%'"
    ).fetchone()[0]


@needs_openssl
@pytest.mark.parametrize("password", ["", "wrong"], ids=["blank", "wrong"])
def test_replacing_the_ca_asks_for_the_admin_password(signed_in, ca_paths, tmp_path, password):
    """A pair whose key is known decrypts every device's HTTPS once trusted, so a
    signed-in session alone must not be enough to put one in (as for backups)."""
    cert_path, key_path = ca_paths
    old_cert, old_key = _cert_pair(tmp_path, "old")
    cert_path.write_bytes(old_cert)
    key_path.write_bytes(old_key)
    new_cert, new_key = _cert_pair(tmp_path, "new")

    upload = _upload_ca(signed_in, new_cert, new_key, password=password)
    regenerate = _regenerate_ca(signed_in, "Home", "Home CA", password=password)

    for resp in (upload, regenerate):
        assert _err(resp, 403)["code"] == "settings.ca.wrong_password"
    assert (cert_path.read_bytes(), key_path.read_bytes()) == (old_cert, old_key)
    assert _ca_refusals() == 1  # the same refusal twice is one Events row

@needs_openssl
def test_ca_upload(signed_in, ca_paths, tmp_path):
    cert_path, key_path = ca_paths
    old_cert, old_key = _cert_pair(tmp_path, "old")
    cert_path.write_bytes(old_cert)
    key_path.write_bytes(old_key)

    def upload(cert, key):
        return _upload_ca(signed_in, cert, key)

    assert _err(signed_in.post("/api/v1/settings/ca-cert/upload", data={
        "ca_cert_file": (io.BytesIO(b"x"), "ca.crt"), "admin_password": API_ADMIN_PASSWORD},
        content_type="multipart/form-data"))["code"] == "settings.ca.pick_both"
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
    assert _err(_regenerate_ca(signed_in, "A/B", "X"))["code"] == "settings.ca.no_slash"
    assert _err(_regenerate_ca(signed_in, " ", "X"))["code"] == "settings.ca.fields_required"
    notice = _notice(_regenerate_ca(signed_in, "Home", "Home CA"))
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
LOGIN_PW = "login-password-xyz"
FAKE_KEY_PEM = b"-----BEGIN PRIVATE KEY-----\nTm90QVJlYWxLZXk=\n-----END PRIVATE KEY-----\n"


def _save_admin(client, **fields):
    """The admin login card's save, with the current password it asks for (internal #463)."""
    return client.put("/api/v1/settings/admin", json={"current_password": API_ADMIN_PASSWORD, **fields})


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
    return _agree(signed_in, raw, preview.get_json()["token"], passphrase)


def _agree(signed_in, raw, token, passphrase=None, admin_password=API_ADMIN_PASSWORD):
    """The restore's second step, with the admin password asked again (internal #463)."""
    return _upload(signed_in, "/api/v1/settings/backup/restore", raw, passphrase,
                   preview_token=token, admin_password=admin_password)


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
    _set("ntfy_token", LOGIN_PW)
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
        for secret in (YT_KEY.encode(), LOGIN_PW.encode(), b"PRIVATE KEY", b"Tm90QVJlYWxLZXk"):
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
    assert config["format_version"] == backup.FORMAT_VERSION
    assert config["secrets"] == {
        "included": True, "names": ["ntfy_token", "yt_api_key", "ca_key"]}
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


def test_a_full_backup_restores_its_secrets_on_a_clean_install(signed_in, ca_paths):
    _with_secrets(ca_paths)
    make_user("kid1")
    raw = _full(signed_in)
    _exec("DELETE FROM users")
    _exec("DELETE FROM settings WHERE key IN ('yt_api_key', 'ntfy_token')")
    notice = _notice(_restore(signed_in, raw, PASSPHRASE))
    assert "settings.restore.no_secrets" not in _codes(notice)
    assert "settings.restore.unprotected" not in _codes(notice)
    assert (_setting("yt_api_key"), _setting("ntfy_token")) == (YT_KEY, LOGIN_PW)
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT username FROM users")] == ["kid1"]
    conn.close()


@needs_openssl
def test_a_full_backup_brings_back_the_same_ca_on_new_hardware(signed_in, ca_paths, tmp_path):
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
def test_a_full_backup_does_not_restore_without_its_passphrase(signed_in, ca_paths, passphrase, code):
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


def test_a_changed_secrets_file_is_refused(signed_in, ca_paths):
    _with_secrets(ca_paths)
    raw = _full(signed_in)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        config, sealed = zf.read("config.json"), bytearray(zf.read("secrets.enc"))
    sealed[-1] ^= 1
    assert _err(_restore(signed_in, _zip(config.decode(), **{"secrets.enc": bytes(sealed)}), PASSPHRASE))["code"] == \
        "settings.restore.wrong_passphrase"
    assert _err(_restore(signed_in, _zip(config.decode(), **{"secrets.enc": b"junk"}), PASSPHRASE))["code"] == \
        "settings.restore.secrets_unreadable"


def test_a_configuration_only_restore_keeps_this_installs_secrets(signed_in, ca_paths):
    _with_secrets(ca_paths)
    raw = _backup(signed_in, "config").data
    _set("yt_api_key", "this-install-key")
    _set("ntfy_token", "this-install-pw")
    notice = _notice(_restore(signed_in, raw))
    assert _codes(notice) == ["settings.restore.done", "settings.restore.no_secrets"]
    assert notice["level"] == "success"
    assert (_setting("yt_api_key"), _setting("ntfy_token")) == ("this-install-key", "this-install-pw")
    assert ca_paths[1].read_bytes() == FAKE_KEY_PEM


def test_a_configuration_only_restore_says_when_youtube_has_no_key(signed_in, ca_paths):
    _set("yt_enabled", "1")
    _set("yt_api_key", YT_KEY)
    raw = _backup(signed_in, "config").data
    _exec("DELETE FROM settings WHERE key = 'yt_api_key'")
    notice = _notice(_restore(signed_in, raw))
    assert _codes(notice)[-1] == "settings.restore.youtube_key_missing"
    assert notice["level"] == "warning"


def test_a_backup_from_before_encryption_restores_with_a_warning(signed_in, ca_paths):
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


def test_restore_round_trip_keeps_the_session_when_the_login_is_the_same(signed_in, ca_paths):
    make_user("kid1")
    raw = _full(signed_in)
    _exec("DELETE FROM users")
    notice = _notice(_restore(signed_in, raw, PASSPHRASE))
    assert _codes(notice) == ["settings.restore.done"]
    conn = db.get_conn()
    assert [r[0] for r in conn.execute("SELECT username FROM users")] == ["kid1"]
    conn.close()
    assert signed_in.get("/api/v1/meta").status_code == 200


def test_restore_with_another_login_ends_every_session(signed_in, ca_paths):
    config = _config_of(_backup(signed_in).data)
    config["settings"]["admin_password_hash"] = auth.hash_password("from-backup")
    notice = _notice(_restore(signed_in, _zip(config)))
    assert "settings.restore.login_changed" in _codes(notice)
    assert notice["level"] == "warning"
    assert signed_in.get("/api/v1/meta").status_code == 401


@needs_openssl
def test_restore_with_the_same_ca_says_unchanged(signed_in, ca_paths, tmp_path):
    cert_path, key_path = ca_paths
    cert, key = _cert_pair(tmp_path, "same")
    cert_path.write_bytes(cert)
    key_path.write_bytes(key)
    raw = _full(signed_in)
    assert _codes(_notice(_restore(signed_in, raw, PASSPHRASE))) == [
        "settings.restore.done", "settings.restore.ca_unchanged"]
    assert not [p for p in cert_path.parent.iterdir() if ".bak" in p.name]


# ---- filtering, catalog ----

def test_filtering_saves_together_and_fails_safe(signed_in):
    before = (_setting("safesearch_enabled", None), _setting("block_page_mode", None))
    assert _err(signed_in.put("/api/v1/settings/filtering", json={
        "safesearch_enabled": True, "block_page_mode": "open"}))["code"] == "settings.filtering.bad_mode"
    assert (_setting("safesearch_enabled", None), _setting("block_page_mode", None)) == before
    assert _notice(signed_in.put("/api/v1/settings/filtering", json={
        "safesearch_enabled": True, "block_page_mode": "redirect"}))["code"] == "settings.filtering.saved"
    assert (_setting("safesearch_enabled"), _setting("block_page_mode")) == ("1", "redirect")


@pytest.mark.parametrize("household, exceptions", [("1", ["Dana"]), ("0", ["Ava", "Ben"])])
def test_the_view_names_whoever_safe_search_differs_for(signed_in, household, exceptions):
    for name, choice in (("Ben", "on"), ("Ava", "on"), ("Dana", "off"), ("Chloe", None)):
        user = make_user(name.lower(), name)
        _exec("UPDATE users SET safesearch = ? WHERE id = ?", (choice, user))
    _exec("INSERT OR REPLACE INTO settings (key, value) VALUES ('safesearch_enabled', ?)", (household,))
    assert signed_in.get("/api/v1/settings").get_json()["filtering"]["safesearch_exceptions"] == exceptions


def test_the_view_lists_every_safesearch_engine_on_until_an_admin_chooses(signed_in):
    assert signed_in.get("/api/v1/settings").get_json()["filtering"]["safesearch_engines"] == [
        {"id": "google", "label": "Google", "enabled": True},
        {"id": "youtube", "label": "YouTube (Restricted Mode, moderate)", "enabled": True},
        {"id": "bing", "label": "Bing", "enabled": True},
        {"id": "duckduckgo", "label": "DuckDuckGo", "enabled": True},
    ]


def test_filtering_saves_the_engine_choice_in_table_order(signed_in):
    body = {"safesearch_enabled": False, "block_page_mode": "terminate"}

    assert _notice(signed_in.put("/api/v1/settings/filtering", json={
        **body, "safesearch_engines": ["duckduckgo", "google"]}))["code"] == "settings.filtering.saved"
    assert _setting("safesearch_engines") == "google,duckduckgo"
    view = signed_in.get("/api/v1/settings").get_json()["filtering"]["safesearch_engines"]
    assert [engine["id"] for engine in view if engine["enabled"]] == ["google", "duckduckgo"]

    _notice(signed_in.put("/api/v1/settings/filtering", json=body))  # no list: the choice stays
    assert _setting("safesearch_engines") == "google,duckduckgo"

    _notice(signed_in.put("/api/v1/settings/filtering", json={**body, "safesearch_engines": []}))
    assert _setting("safesearch_engines", None) == ""


def test_an_unknown_engine_is_refused_before_anything_is_saved(signed_in):
    error = _err(signed_in.put("/api/v1/settings/filtering", json={
        "safesearch_enabled": True, "block_page_mode": "terminate",
        "safesearch_engines": ["google", "ask"]}))

    assert (error["code"], error["field"], error["params"]) == (
        "settings.filtering.unknown_engine", "safesearch_engines", {"engine": "ask"})
    assert _setting("safesearch_engines", None) is None


def test_an_unreadable_engine_table_empties_the_list_but_not_the_settings_page(signed_in, monkeypatch):
    _set("safesearch_engines", "bing")

    def broken(*_args):
        raise ValueError("safesearch.json: needs an \"engines\" object")

    monkeypatch.setattr(safesearch_table, "shared", broken)
    resp = signed_in.get("/api/v1/settings")

    assert resp.status_code == 200
    assert resp.get_json()["filtering"]["safesearch_engines"] == []
    assert _notice(signed_in.put("/api/v1/settings/filtering", json={
        "safesearch_enabled": True, "block_page_mode": "terminate"}))["code"] == \
        "settings.filtering.saved"
    assert (_setting("safesearch_enabled"), _setting("safesearch_engines")) == ("1", "bing")


# ---- the resolver ----

CLOUDFLARE = ["https://cloudflare-dns.com/dns-query (1.1.1.1)", "https://cloudflare-dns.com/dns-query (1.0.0.1)"]


def _resolver(signed_in, **over):
    body = {"mode": "forward", "forwarders": CLOUDFLARE, "protocol": "Https", "dnssec_validation": True, **over}
    return signed_in.put("/api/v1/settings/resolver", json=body)


def test_resolver_saves_a_preset_and_says_when_it_applies(signed_in):
    assert _codes(_notice(_resolver(signed_in))) == ["settings.resolver.saved", "dns.apply.not_running"]
    assert json.loads(_setting("dns_forwarders")) == CLOUDFLARE
    assert (_setting("dns_upstream_mode"), _setting("dns_forwarder_protocol"), _setting("dns_dnssec_validation")) == (
        "forward", "Https", "1")
    resolver = signed_in.get("/api/v1/settings").get_json()["resolver"]
    assert (resolver["preset"], resolver["forwarders"]) == ("cloudflare", CLOUDFLARE)


def test_resolver_recursion_keeps_the_forwarders_for_later(signed_in):
    _notice(_resolver(signed_in, mode="recursive", dnssec_validation=False))
    assert (_setting("dns_upstream_mode"), _setting("dns_dnssec_validation")) == ("recursive", "0")
    assert json.loads(_setting("dns_forwarders")) == CLOUDFLARE


@pytest.mark.parametrize("over, code, field", [
    ({"mode": "sideways"}, "settings.resolver.unknown_mode", "mode"),
    ({"forwarders": []}, "settings.resolver.no_forwarder", "forwarders"),
    ({"forwarders": ["9.9.9.9"]}, "settings.resolver.bad_forwarder", "forwarders"),
    ({"protocol": "Doh"}, "settings.resolver.bad_protocol", "protocol"),
    ({"forwarders": CLOUDFLARE * 6}, "validation.too_many", "forwarders"),
    ({"forwarders": "1.1.1.1"}, "validation.invalid", "forwarders"),
    ({"dnssec_validation": "yes"}, "validation.invalid", "dnssec_validation"),
])
def test_resolver_refusals_save_nothing(signed_in, over, code, field):
    error = _err(_resolver(signed_in, **over))
    assert (error["code"], error["field"]) == (code, field)
    assert (_setting("dns_upstream_mode"), _setting("dns_forwarders")) == ("", "")


def test_a_refused_forwarder_is_named(signed_in):
    assert _err(_resolver(signed_in, forwarders=["9.9.9.9"]))["params"] == {"value": "9.9.9.9"}


def test_the_backups_are_cloudflare_and_google_until_changed_and_show_on_the_resolver_card(signed_in):
    assert signed_in.get("/api/v1/settings").get_json()["resolver"]["backup"] == ["cloudflare", "google"]

    _notice(_resolver(signed_in, backup=[]))

    assert _setting("dns_backup_resolver") == "[]"
    assert signed_in.get("/api/v1/settings").get_json()["resolver"]["backup"] == []


def test_a_resolver_save_without_a_backup_keeps_the_backup(signed_in):
    _notice(_resolver(signed_in, backup=["google"]))
    _notice(_resolver(signed_in))

    assert _setting("dns_backup_resolver") == '["google"]'


@pytest.mark.parametrize("backup, code", [
    (["Google"], "settings.resolver.bad_backup"),
    ("google", "validation.invalid"),
    (["quad9", "cloudflare", "google", "google"], "validation.too_many"),
])
def test_a_refused_backup_saves_nothing(signed_in, backup, code):
    error = _err(_resolver(signed_in, backup=backup))

    assert (error["code"], error["field"]) == (code, "backup")
    assert (_setting("dns_backup_resolver"), _setting("dns_forwarders")) == ("", "")


# ---- DNS protections ----

def _protections(signed_in, **over):
    body = {"aaaa_filter": True, "rebinding": True, "rebinding_allowed": [], **over}
    return signed_in.put("/api/v1/settings/protections", json=body)


def test_protections_save_together_and_carry_the_apply_note(signed_in):
    notice = _notice(_protections(signed_in, aaaa_filter=False, rebinding_allowed=[" Plex.Direct ", "home.arpa", ""]))

    assert _codes(notice) == ["settings.protections.saved", "dns.apply.not_running"]
    assert (_setting("dns_aaaa_filter"), _setting("dns_rebinding_protection"), _setting("dns_rebinding_allowed")) == (
        "0", "1", '["home.arpa", "plex.direct"]')
    assert signed_in.get("/api/v1/settings").get_json()["protections"] == {
        "aaaa_filter": False, "rebinding": True, "rebinding_allowed": ["home.arpa", "plex.direct"],
    }


def test_an_omitted_protection_switch_stays_on(signed_in):
    _notice(signed_in.put("/api/v1/settings/protections", json={"rebinding_allowed": []}))

    assert (_setting("dns_aaaa_filter"), _setting("dns_rebinding_protection")) == ("1", "1")


@pytest.mark.parametrize("allowed, code, params", [
    (["*.plex.direct"], "settings.protections.bad_suffix", {"value": "*.plex.direct"}),
    (["plex.direct", "http://nas.example"], "settings.protections.bad_suffix", {"value": "http://nas.example"}),
    ([f"n{i}.example" for i in range(51)], "settings.protections.too_many_names", {"max": "50"}),
])
def test_protections_refusals_save_nothing(signed_in, allowed, code, params):
    error = _err(_protections(signed_in, rebinding=False, rebinding_allowed=allowed))

    assert (error["code"], error["params"], error["field"]) == (code, params, "rebinding_allowed")
    assert (_setting("dns_rebinding_protection", "unset"), _setting("dns_rebinding_allowed", "unset")) == (
        "unset", "unset")


def test_protection_exceptions_must_be_a_list_of_text(signed_in):
    error = _err(_protections(signed_in, rebinding_allowed="plex.direct"))

    assert (error["code"], error["field"]) == ("validation.invalid", "rebinding_allowed")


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


@pytest.mark.parametrize("raw, saved", [
    ("192.168.1.0/24 192.168.1.200", "192.168.1.0/24"),
    ("192.168.1.200 192.168.1.0/24", "192.168.1.0/24"),
    ("192.168.1.0/24, 192.168.0.0/16 10.0.0.0/8", "192.168.0.0/16 10.0.0.0/8"),
    ("192.168.1.0/24 192.168.2.0/24", "192.168.1.0/24 192.168.2.0/24"),
], ids=["address-in-lan", "address-first", "nested-ranges", "side-by-side"])
def test_network_leaves_out_a_network_inside_another(signed_in, raw, saved):
    """internal #463: nftables refuses overlapping entries in one set, so a nested network kept lan_v4 from loading."""
    _network(signed_in, local_network=raw)
    assert _setting("local_network") == saved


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


@pytest.mark.parametrize("path, body, code, changed", [
    ("network", {"snat_enabled": False}, "settings.network.saved_only", {"snat_enabled": "0"}),
    ("network", {"local_network": ""}, "settings.network.saved_no_lan", {"local_network": ""}),
    ("network", {"network_sweep_interval_minutes": 5}, "settings.network.saved_sweep_off",
     {"network_sweep_interval_minutes": "5"}),
    ("filtering", {"block_page_mode": "terminate"}, "settings.filtering.saved", {"block_page_mode": "terminate"}),
    ("filtering", {"safesearch_enabled": False}, "settings.filtering.saved_safesearch", {"safesearch_enabled": "0"}),
    ("household", {"household_time_zone": "UTC"}, "settings.household.saved_zone", {"household_time_zone": "UTC"}),
    ("household", {"optigate_hostname_prefix": ""}, "settings.household.saved_pending",
     {"optigate_hostname_prefix": "optigate"}),
], ids=["masquerade", "no-lan", "interval", "block-page", "safe-search", "zone", "help-page"])
def test_a_save_changes_only_what_it_names(signed_in, path, body, code, changed):
    """internal #771: each setting has its own form, whose copy of the others may be old."""
    stored = {"local_network": "10.1.0.0/16", "network_sweep_enabled": "0", "network_sweep_interval_minutes": "45",
              "arp_stall_detector_enabled": "0", "snat_enabled": "1", "safesearch_enabled": "1",
              "safesearch_engines": "bing", "block_page_mode": "redirect", "household_time_zone": "America/New_York",
              "optigate_hostname_prefix": "gate"}
    for name, value in stored.items():
        _set(name, value)

    assert _notice(signed_in.put(f"/api/v1/settings/{path}", json=body))["code"] == code

    assert {name: _setting(name) for name in stored} == {**stored, **changed}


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
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    notice = _notice(signed_in.put("/api/v1/settings/household",
                                   json={"household_time_zone": "UTC", "optigate_hostname_prefix": "Gate-1"}))
    # Squid reads the block page's address when the proxy starts (internal #209).
    assert (notice["code"], notice["params"]) == ("settings.household.saved_renamed", {"host": "gate-1.home"})
    assert _codes(notice) == ["settings.household.saved_renamed", "dns.apply.not_running"]
    notice = _notice(signed_in.put("/api/v1/settings/household",
                                   json={"household_time_zone": "UTC", "optigate_hostname_prefix": "gate-1"}))
    assert (notice["code"], notice["params"]) == ("settings.household.saved_live", {"host": "gate-1.home"})
    assert _codes(notice) == ["settings.household.saved_live", "dns.apply.not_running"]


def test_saving_only_the_address_leaves_an_unset_time_zone_unset(signed_in):
    """internal #463: the Troubleshooting page saved the "UTC" shown for an unset
    zone, so the browser's zone was never offered again."""
    notice = _notice(signed_in.put("/api/v1/settings/household", json={"optigate_hostname_prefix": "gate"}))

    assert notice["code"].startswith("settings.household.saved")
    assert (_setting("household_time_zone"), _setting("optigate_hostname_prefix")) == ("", "gate")
    household = signed_in.get("/api/v1/settings").get_json()["household"]
    assert household["household_time_zone_unset"] is True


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

def test_a_password_can_be_longer_than_72_bytes_gh117(signed_in):
    long_pw = "\u00e9" * 50
    _notice(_save_admin(signed_in, admin_username=API_ADMIN_USER, admin_password=long_pw))
    assert auth.verify_password(long_pw, _setting("admin_password_hash"))


def _config_with(signed_in, **settings):
    """A backup from before internal #176, whose config carried credentials."""
    config = _config_of(_backup(signed_in).data)
    config["format_version"] = 6
    config["settings"].update(settings)
    return _zip(config)


@needs_openssl
def test_restore_with_a_bad_ca_restores_the_rest(signed_in, ca_paths, tmp_path):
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

def _secrets_conn():
    from services.settings_accounts import StartupSecrets
    conn = db.get_conn()
    return StartupSecrets(conn), conn


def test_start_up_encrypts_secrets_left_in_plain_text(signed_in):
    _set("ntfy_token", "from-before")
    _set("yt_api_key", YT_KEY)
    startup_secrets, conn = _secrets_conn()
    try:
        assert startup_secrets.encrypt() == ["yt_api_key", "ntfy_token"]
        assert startup_secrets.encrypt() == []
    finally:
        conn.close()
    assert _raw_setting("ntfy_token").startswith("enc:v1:") and _raw_setting("yt_api_key").startswith("enc:v1:")
    assert (_setting("ntfy_token"), _setting("yt_api_key")) == ("from-before", YT_KEY)


def test_start_up_leaves_them_for_a_running_controller_that_may_be_older(signed_in, monkeypatch):
    """An image from before this change can only read plain text; the
    controller converts them at its own start."""
    _set("ntfy_token", "from-before")
    from services import health

    startup_secrets, conn = _secrets_conn()
    monkeypatch.setattr(health, "interception_controller_is_up", lambda c: True)
    try:
        assert startup_secrets.encrypt() == []
    finally:
        conn.close()
    assert _raw_setting("ntfy_token") == "from-before"


def test_the_view_shows_no_stored_secret(signed_in):
    conn = db.get_conn()
    stored_secrets.set_secret(conn, "ntfy_token", LOGIN_PW)
    conn.close()
    text = signed_in.get("/api/v1/settings").get_data(as_text=True)
    assert LOGIN_PW not in text and "enc:v1:" not in text


def test_leftover_first_run_passwords_are_named_once_they_are_no_longer_needed(signed_in):
    startup_secrets, conn = _secrets_conn()
    try:
        # Compose no longer passes ADGUARD_PASSWORD; nothing reads it since AdGuard was removed.
        env = {"DASHBOARD_PASSWORD": "x", "ADGUARD_PASSWORD": "y"}
        assert startup_secrets.leftover_first_run_passwords(env) == ["DASHBOARD_PASSWORD"]
        assert startup_secrets.leftover_first_run_passwords({"DASHBOARD_PASSWORD": ""}) == []
        # Before the first start has stored the admin login, it is needed.
        conn.execute("DELETE FROM settings WHERE key = 'admin_password_hash'")
        assert startup_secrets.leftover_first_run_passwords(env) == []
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


def test_the_preview_lists_the_switches_a_restore_will_flip_and_changes_nothing(signed_in, ca_paths):
    alex = make_user("alex", display_name="Alex")
    _crunchyroll(True, alex)
    raw = _backup(signed_in).data
    _crunchyroll(False)
    _exec("DELETE FROM integration_people")

    body = _preview(signed_in, raw).get_json()

    assert body["format_version"] == backup.FORMAT_VERSION and body["carries_switches"] is True
    assert body["changes"] == [
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": None},
        {"integration": "crunchyroll", "name": "Crunchyroll", "enabled": True, "person": "Alex"},
    ]
    assert len(body["token"]) == 64
    # Nothing happened yet.
    assert _raw_setting("crunchyroll_enabled") == "0"
    assert _count("SELECT COUNT(*) FROM integration_people") == 0

    # Agreeing applies exactly that, and the Events page says who switched it.
    notice = _notice(_agree(signed_in, raw, body["token"]))
    assert _codes(notice)[0] == "settings.restore.done"
    assert _raw_setting("crunchyroll_enabled") == "1"
    assert _count("SELECT COUNT(*) FROM integration_people") == 1
    assert _count("SELECT COUNT(*) FROM system_events WHERE source = 'integrations' "
                  "AND message = 'Crunchyroll integration switched on by a restored backup.'") == 1
    # The same file again flips nothing, and logs nothing more.
    assert _preview(signed_in, raw).get_json()["changes"] == []
    _restore(signed_in, raw)
    assert _count("SELECT COUNT(*) FROM system_events WHERE message LIKE '%by a restored backup.'") == 1


def test_the_preview_says_when_a_backup_is_from_before_switches_were_saved(signed_in, ca_paths):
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


def test_a_backup_with_an_integration_this_install_lacks_restores_the_rest_and_says_so(
        signed_in, ca_paths):
    """internal #152: an integration folder's section with no folder here."""
    make_user("kid1")
    config = _config_of(_backup(signed_in).data)
    assert _preview(signed_in, _zip(config)).get_json()["skipped"] == []
    config.setdefault("integrations", {})["example"] = {
        "name": "Example", "settings": {"example_enabled": "1"}, "tables": {}}
    _exec("DELETE FROM users")
    raw = _zip(config)
    body = _preview(signed_in, raw).get_json()
    assert body["skipped"] == ["Example"]
    notice = _notice(_agree(signed_in, raw, body["token"]))
    assert "settings.restore.skipped" in _codes(notice)
    assert _count("SELECT COUNT(*) FROM users") == 1
    assert _raw_setting("example_enabled") is None


def test_a_full_backup_needs_its_passphrase_for_the_preview(signed_in, ca_paths):
    _with_secrets(ca_paths)
    raw = _full(signed_in)
    assert _err(_preview(signed_in, raw))["code"] == "settings.restore.passphrase_required"
    assert _err(_preview(signed_in, raw, "not the passphrase"))["code"] == "settings.restore.wrong_passphrase"
    assert _preview(signed_in, raw, PASSPHRASE).get_json()["changes"] == []


def test_the_api_does_not_restore_without_an_agreed_preview(signed_in, ca_paths):
    make_user("kid1")
    raw = _backup(signed_in).data
    _exec("DELETE FROM users")
    resp = _upload(signed_in, "/api/v1/settings/backup/restore", raw)
    assert _err(resp)["code"] == "settings.restore.preview_required"
    assert _count("SELECT COUNT(*) FROM users") == 0


@pytest.mark.parametrize("password", ["", "not-the-password"], ids=["missing", "wrong"])
def test_a_session_alone_cannot_restore_a_backup_gh463(signed_in, ca_paths, password):
    make_user("kid1")
    raw = _backup(signed_in).data
    _exec("DELETE FROM users")
    token = _preview(signed_in, raw).get_json()["token"]

    resp = _agree(signed_in, raw, token, admin_password=password)

    assert (_err(resp, 403)["code"], _err(resp, 403)["field"]) == ("settings.backup.wrong_password", "admin_password")
    assert _count("SELECT COUNT(*) FROM users") == 0


def test_a_restore_is_refused_when_it_would_no_longer_do_what_was_agreed(signed_in, ca_paths):
    make_user("kid1")
    _crunchyroll(True)
    raw = _backup(signed_in).data
    token = _preview(signed_in, raw).get_json()["token"]  # agreed: no switch changes
    _crunchyroll(False)  # ...then someone turns it off

    resp = _agree(signed_in, raw, token)
    assert _err(resp, 409)["code"] == "settings.restore.preview_changed"
    assert _raw_setting("crunchyroll_enabled") == "0"

    assert _err(_agree(signed_in, raw, "\u00e9" * 64), 409)["code"] == "settings.restore.preview_changed"

    # A token is for one file: another backup can't be restored with it.
    _crunchyroll(True)
    make_user("kid2")
    other = _backup(signed_in).data
    resp = _agree(signed_in, other, token)
    assert _err(resp, 409)["code"] == "settings.restore.preview_changed"


def test_a_restore_says_the_downloaded_category_lists_are_downloading_again(signed_in, ca_paths):
    """internal #356: the backup carries no downloaded list, so category blocking
    is incomplete until the controller has downloaded them again."""
    _exec("INSERT INTO categories (name, subscription_url, created_at) "
          "VALUES ('Gambling', 'https://lists.example/g.txt', '2026-10-30T12:00:00Z')")
    raw = _backup(signed_in, "config").data
    notice = _notice(_restore(signed_in, raw))
    assert _codes(notice)[-1] == "settings.restore.categories_downloading"
    last = notice
    while last.get("followup"):
        last = last["followup"]
    assert last["params"] == {"count": 1} and notice["level"] == "warning"
    conn = db.get_conn()
    try:
        assert category_fetch.sync_pending(conn) is not None
    finally:
        conn.close()


@pytest.mark.parametrize("days", [3651, 10**12, 10**30], ids=["just-over", "huge", "past-an-integer"])
def test_a_number_of_days_no_device_is_that_old_is_refused(signed_in, days):
    answer = signed_in.put("/api/v1/settings/device-stale-days", json={"device_stale_days": days})
    assert _err(answer)["code"] == "settings.stale.invalid"
    assert signed_in.get("/api/v1/settings").status_code == 200


def test_the_settings_open_with_a_number_of_days_an_older_version_took(signed_in):
    conn = db.get_conn()
    try:
        db.set_setting(conn, "device_stale_days", str(10**12))
    finally:
        conn.close()

    assert signed_in.get("/api/v1/settings").status_code == 200


def test_a_sweep_less_often_than_every_30_days_is_refused(signed_in):
    answer = signed_in.put("/api/v1/settings/network", json={"network_sweep_interval_minutes": 30 * 24 * 60 + 1})
    assert _err(answer)["code"] == "settings.network.bad_interval"
