"""dashboard/services/settings_*.py: the Settings cards' classes on their own -- what the API tests in
tests/test_api_settings.py can't reach (a request's own checks run first) or can't see."""
from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import types
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, load_pem_private_key

import backup
import db
import dns_layout
import secret_envelope
import stored_secrets
from kept_phones import PhoneOutcome
from services import dns_health, health, settings_ca, settings_restore
from services.result import ServiceError
from services.settings_accounts import DELETE_CHARACTER, AdminLogin
from services.settings_backup import BackupExport
from services.settings_cards import NetworkCard, StaleDevicesCard
from services.settings_filtering import REWRITE_DNS_DOWN, REWRITE_LIVE, OptiGateRewrite
from services.settings_restore import BackupRestore, OpenedBackup
from services.settings_ca import CA_SUBJECT_MAX_LENGTH, CA_UPLOAD_MAX_BYTES, CaPair, CaPaths, CaStore, PrivateFile

needs_openssl = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
PASSPHRASE = "a long enough passphrase"


def _pair(tmp_path, name, *extensions):
    cert_path, key_path = tmp_path / f"{name}_cert.pem", tmp_path / f"{name}_key.pem"
    args = ["openssl", "req", "-new", "-newkey", "rsa:2048", "-sha256", "-days", "365", "-nodes", "-x509",
            "-keyout", str(key_path), "-out", str(cert_path), "-subj", f"/O=Test/CN={name}"]
    for extension in extensions:
        args += ["-addext", extension]
    subprocess.run(args, check=True, capture_output=True)
    return CaPair(cert_path.read_bytes(), key_path.read_bytes())


@pytest.fixture
def store(tmp_path):
    folder = tmp_path / "ssl_cert"
    folder.mkdir()
    paths = CaPaths(folder / "ca_cert.pem", folder / "ca_key.pem")
    return paths, CaStore(paths)


# ---- the CA ----

@needs_openssl
def test_a_ca_without_certificate_signing_is_refused(tmp_path):
    pair = _pair(tmp_path, "nosign", "basicConstraints=critical,CA:TRUE", "keyUsage=critical,cRLSign")
    assert pair.problem()[0] == "settings.ca.no_cert_sign"


@needs_openssl
def test_a_usable_pair_has_no_problem(tmp_path):
    pair = _pair(tmp_path, "good", "basicConstraints=critical,CA:TRUE", "keyUsage=critical,keyCertSign,cRLSign")
    assert pair.problem() is None


@pytest.mark.parametrize("cert_size, key_size", [(CA_UPLOAD_MAX_BYTES + 1, 10), (10, CA_UPLOAD_MAX_BYTES + 1)])
def test_either_file_too_large_is_refused_before_openssl(store, monkeypatch, cert_size, key_size):
    monkeypatch.setattr(settings_ca.subprocess, "run", lambda *a, **k: pytest.fail("openssl ran"))
    with pytest.raises(ServiceError) as caught:
        store[1].upload(b"c" * cert_size, b"k" * key_size)
    assert caught.value.code == "settings.ca.too_large"


# ---- the CA's private key never leaves the box (internal #819) ----

CA_EXTENSIONS = ("basicConstraints=critical,CA:TRUE", "keyUsage=critical,keyCertSign,cRLSign")


def _der(cert_pem: bytes) -> bytes:
    return x509.load_pem_x509_certificate(cert_pem).public_bytes(Encoding.DER)


@needs_openssl
@pytest.mark.parametrize("order", ["certificate first", "key first"])
def test_a_combined_file_stores_only_its_certificate(store, tmp_path, order):
    paths, ca = store
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)
    combined = good.cert_pem + good.key_pem if order == "certificate first" else good.key_pem + good.cert_pem

    notice = ca.upload(combined, good.key_pem)

    assert paths.cert.read_bytes() == good.cert_pem and paths.key.read_bytes() == good.key_pem
    assert (notice.code, notice.followup.code) == ("settings.ca.replaced", "settings.ca.key_left_out")


@needs_openssl
def test_an_ordinary_pair_is_stored_as_given_without_a_word_about_keys(store, tmp_path):
    paths, ca = store
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)

    assert ca.upload(good.cert_pem, good.key_pem).followup is None
    assert paths.cert.read_bytes() == good.cert_pem


@needs_openssl
def test_a_binary_certificate_is_converted_and_a_binary_key_refused(store, tmp_path):
    paths, ca = store
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)
    ca.upload(_der(good.cert_pem), good.key_pem)
    assert paths.cert.read_bytes().split() == good.cert_pem.split()

    key_der = load_pem_private_key(good.key_pem, None).private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
    with pytest.raises(ServiceError) as caught:
        ca.upload(good.cert_pem, key_der)
    assert caught.value.code == "settings.ca.key_not_pem"


@needs_openssl
def test_a_certificate_openssl_reads_but_nobody_may_download_is_refused(store, tmp_path):
    """openssl also takes the label TRUSTED CERTIFICATE, which PublicCertificate doesn't publish."""
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)
    trusted = good.cert_pem.replace(b" CERTIFICATE", b" TRUSTED CERTIFICATE")

    with pytest.raises(ServiceError) as caught:
        store[1].upload(trusted + good.key_pem, good.key_pem)
    assert caught.value.code == "settings.ca.not_x509"


@needs_openssl
def test_a_restored_combined_file_stores_only_its_certificate(conn, store, tmp_path):
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)
    raw = _zip(backup.export_config(conn), **{"ca_cert.pem": good.cert_pem + good.key_pem, "ca_key.pem": good.key_pem})

    notice = _restore(conn, store).restore(raw)

    assert store[0].cert.read_bytes() == good.cert_pem
    assert "settings.ca.key_left_out" in json.dumps(notice.to_json())


@needs_openssl
def test_a_combined_file_already_on_disk_is_cleaned_once_and_events_asks_for_a_new_ca(conn, store, tmp_path):
    paths, ca = store
    good = _pair(tmp_path, "good", *CA_EXTENSIONS)
    paths.cert.write_bytes(good.cert_pem + good.key_pem)
    paths.key.write_bytes(good.key_pem)

    ca.take_out_private_key(conn)
    ca.take_out_private_key(conn)

    assert paths.cert.read_bytes() == good.cert_pem and paths.key.read_bytes() == good.key_pem
    events = [row["message"] for row in conn.execute("SELECT message FROM system_events WHERE severity = 'error'")]
    assert len(events) == 1 and "Make a new CA certificate" in events[0]


def test_a_missing_or_unreadable_certificate_file_is_left_alone(conn, store):
    paths, ca = store
    ca.take_out_private_key(conn)
    paths.cert.write_bytes(b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
    ca.take_out_private_key(conn)

    assert b"PRIVATE KEY" in paths.cert.read_bytes()


def test_the_store_holds_a_pair_only_when_both_files_match(store):
    paths, ca = store
    assert ca.current() is None

    paths.cert.write_bytes(b"CERT")
    assert ca.current() is None and not ca.holds(CaPair(b"CERT", b"KEY"))

    paths.key.write_bytes(b"KEY")
    assert ca.holds(CaPair(b"CERT", b"KEY"))
    assert not ca.holds(CaPair(b"CERT", b"OTHER KEY"))
    assert not ca.holds(CaPair(b"OTHER CERT", b"KEY"))


@needs_openssl
def test_the_info_names_subject_expiry_and_fingerprint(store, tmp_path):
    paths, ca = store
    pair = _pair(tmp_path, "shown", "basicConstraints=critical,CA:TRUE")
    paths.cert.write_bytes(pair.cert_pem)
    info = ca.info()
    assert "CN" in info["subject"] and "shown" in info["subject"]
    assert info["expires"] and len(info["fingerprint"].split(":")) == 32


def test_no_info_without_a_certificate(store):
    assert store[1].info() is None


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_a_private_file_is_owner_only(tmp_path):
    path = tmp_path / "key.pem"
    PrivateFile(path).write(b"KEY")
    assert path.read_bytes() == b"KEY"
    assert stat.S_IMODE(path.stat().st_mode) == settings_ca.PRIVATE_FILE_MODE == 0o600


def test_regenerate_clips_the_subject_and_writes_the_new_pair(store, monkeypatch):
    paths, ca = store
    seen = []

    def openssl(args, **_options):
        seen.append(args)
        (key_out, cert_out) = (args[args.index("-keyout") + 1], args[args.index("-out") + 1])
        open(key_out, "wb").write(b"NEW KEY")
        open(cert_out, "wb").write(b"NEW CERT")
        return types.SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(settings_ca.subprocess, "run", openssl)
    notice = ca.regenerate("O" * 205, "  Home CA  ")
    subject = seen[0][seen[0].index("-subj") + 1]
    assert CA_SUBJECT_MAX_LENGTH == 200 and subject == f"/O={'O' * 200}/CN=Home CA"
    assert seen[0][seen[0].index("-days") + 1] == "3650" and "rsa:2048" in seen[0]
    assert (paths.cert.read_bytes(), paths.key.read_bytes()) == (b"NEW CERT", b"NEW KEY")
    assert notice.code == "settings.ca.regenerated"


# ---- backup ----

def test_an_unknown_backup_kind_is_refused(conn, store):
    with pytest.raises(ServiceError) as caught:
        BackupExport(conn, store[1]).zip("everything", PASSPHRASE)
    assert caught.value.code == "settings.backup.bad_kind"


# ---- restore ----

CONFIG = {"format_version": 9}


def _zip(config=None, **files) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("config.json", json.dumps(config or CONFIG))
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _restore(conn, store) -> BackupRestore:
    return BackupRestore(conn, store[1])


def test_a_plain_ca_key_marks_an_old_backup_unprotected():
    opened = OpenedBackup.read(_zip(**{"ca_cert.pem": b"CERT", "ca_key.pem": b"KEY"}), "")
    assert opened.unprotected and not opened.sealed
    assert (opened.ca_pair.cert_pem, opened.ca_pair.key_pem) == (b"CERT", b"KEY")


def test_replacing_the_ca_twice_in_one_second_keeps_every_earlier_pair(store, monkeypatch):
    """internal #463: the second replace's backup took the first one's name, so the pair from before both was
    lost for good."""
    paths, ca_store = store

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(settings_ca, "datetime", FrozenClock)
    for name in (b"first", b"second", b"third"):
        ca_store.replace(CaPair(b"CERT " + name, b"KEY " + name))

    backups = sorted(p.name for p in paths.cert.parent.glob("ca_cert.*.bak.pem"))
    assert backups == ["ca_cert.20261208T120000Z-2.bak.pem", "ca_cert.20261208T120000Z.bak.pem"]
    assert sorted(p.read_bytes() for p in paths.cert.parent.glob("ca_key.*.bak.pem")) == [b"KEY first", b"KEY second"]
    assert ca_store.current().cert_pem == b"CERT third"


def test_a_failed_ca_write_leaves_the_installed_pair_whole(store):
    """internal #463: the certificate was written in place before the key, so a failure between the two left
    a certificate Squid couldn't use with the key beside it."""
    paths, ca_store = store
    ca_store.replace(CaPair(b"CERT old", b"KEY old"))
    paths.cert.with_name(paths.cert.name + ".tmp").mkdir()  # the new certificate can't be written

    with pytest.raises(OSError):
        ca_store.replace(CaPair(b"CERT new", b"KEY new"))
    assert (ca_store.current().cert_pem, ca_store.current().key_pem) == (b"CERT old", b"KEY old")


def test_a_certificate_without_its_key_is_no_pair():
    assert OpenedBackup.read(_zip(**{"ca_cert.pem": b"CERT"}), "").ca_pair is None


def test_a_sealed_backup_is_protected_whatever_its_config_says(monkeypatch):
    monkeypatch.setattr(backup, "has_unprotected_secrets", lambda data: True)
    sealed = secret_envelope.seal(json.dumps({"settings": {}}).encode("utf-8"), PASSPHRASE)
    opened = OpenedBackup.read(_zip(**{"secrets.enc": sealed}), PASSPHRASE)
    assert opened.sealed and not opened.unprotected


def test_an_oversized_backup_is_refused(monkeypatch):
    monkeypatch.setattr(settings_restore, "BACKUP_UPLOAD_MAX_BYTES", 10)
    with pytest.raises(ServiceError) as caught:
        OpenedBackup.read(b"x" * 11, "")
    assert caught.value.code == "settings.restore.too_large"


def test_the_preview_token_covers_the_skipped_integrations(conn, store, monkeypatch):
    restore = _restore(conn, store)
    monkeypatch.setattr(backup, "switch_changes", lambda c, data: [])
    monkeypatch.setattr(backup, "phone_outcomes", lambda c, data, secrets: [])
    raw = _zip()
    monkeypatch.setattr(backup, "skipped_integrations", lambda data: [])
    none_skipped = restore.preview(raw)["token"]
    monkeypatch.setattr(backup, "skipped_integrations", lambda data: ["Another integration"])
    assert restore.preview(raw)["token"] != none_skipped


def test_the_preview_names_the_managed_phones_and_its_token_covers_them(conn, store, monkeypatch):
    """internal #819: a phone set up between the preview and Agree is a new list to agree to."""
    restore = _restore(conn, store)
    monkeypatch.setattr(backup, "switch_changes", lambda c, data: [])
    raw = _zip()
    monkeypatch.setattr(backup, "phone_outcomes", lambda c, data, secrets: [])
    no_phones = restore.preview(raw)
    monkeypatch.setattr(backup, "phone_outcomes", lambda c, data, secrets: [PhoneOutcome("Ava's phone", False)])
    with_phone = restore.preview(raw)

    assert (no_phones["phones"], with_phone["phones"]) == ([], [{"name": "Ava's phone", "kept": False}])
    assert with_phone["token"] != no_phones["token"]


def test_a_new_admin_username_alone_ends_every_sign_in(conn, store):
    before = {"admin_username": "admin", "admin_password_hash": "h"}
    notices = _restore(conn, store)._credential_notices(before, {**before, "admin_username": "parent"})
    assert [notice.code for notice in notices] == ["settings.restore.login_changed"]


def test_a_config_only_restore_warns_about_youtube_only_without_its_key(conn, store):
    restore = _restore(conn, store)
    opened = OpenedBackup(b"", CONFIG, None, None, False, False)
    db.set_setting(conn, "yt_enabled", "1")
    assert [notice.code for notice in restore._secret_notices(opened)] == [
        "settings.restore.no_secrets", "settings.restore.youtube_key_missing"]

    stored_secrets.set_secret(conn, "yt_api_key", "a key")
    assert [notice.code for notice in restore._secret_notices(opened)] == ["settings.restore.no_secrets"]


@pytest.mark.parametrize("count, words", [(1, "category list is downloading"), (2, "category lists are downloading")])
def test_the_category_notice_counts_the_lists(conn, store, count, words):
    for index in range(count):
        conn.execute("INSERT INTO categories (name, subscription_url, created_at) VALUES (?, ?, ?)",
                     (f"list {index}", f"https://lists.example/{index}.txt", db.now_iso()))
    [notice] = _restore(conn, store)._category_notices()
    assert words in notice.text and notice.params == {"count": count}


# ---- accounts ----

def test_a_delete_character_is_no_username(conn):
    with pytest.raises(ServiceError) as caught:
        AdminLogin(conn).update("ad" + chr(DELETE_CHARACTER) + "min", "", keep_token=None)
    assert caught.value.code == "settings.admin.username_invalid"


def test_a_new_password_is_never_saved_without_ending_the_other_sign_ins(conn, monkeypatch):
    """internal #463: the save and `revoke_all` autocommitted one by one, so a failure between them left a
    new password with a stolen session still signed in."""
    from services import settings_accounts

    db.set_setting(conn, "admin_username", "admin")
    db.set_setting(conn, "admin_password_hash", "old-hash")

    def fail(*args, **kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(settings_accounts.admin_sessions, "revoke_all", fail)
    with pytest.raises(RuntimeError):
        AdminLogin(conn).update("renamed", "a new password", keep_token=None)
    assert (db.get_setting(conn, "admin_username"), db.get_setting(conn, "admin_password_hash")) == \
        ("admin", "old-hash")


# ---- the troubleshooting status ----

def _status_file(directory, at: datetime) -> None:
    (directory / dns_layout.STATUS_FILE).write_text(json.dumps({
        "schema": 1, "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "policy_version": "a" * 64, "policy_error": None,
    }), encoding="utf-8")


def test_a_dns_app_that_stopped_reporting_leaves_the_hostname_down(conn, monkeypatch, tmp_path):
    """The hostname is answered from the policy, so a DNS App that stopped reporting may not answer it."""
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path))
    monkeypatch.setattr(health, "interception_controller_is_up", lambda c: True)
    db.set_setting(conn, dns_layout.POLICY_VERSION_SETTING, "a" * 64)
    now = datetime.now(timezone.utc)
    _status_file(tmp_path, now)
    assert OptiGateRewrite(conn).status_view()["status"] == REWRITE_LIVE

    _status_file(tmp_path, now - timedelta(hours=1))
    assert OptiGateRewrite(conn).status_view()["status"] == REWRITE_DNS_DOWN


# ---- network and devices ----

def test_a_sweep_request_with_the_controller_up_is_plain(conn, monkeypatch):
    monkeypatch.setattr(health, "interception_controller_is_up", lambda c: True)
    notice = NetworkCard(conn).run_sweep()
    assert (notice.code, notice.level) == ("settings.sweep.requested", "success")


@pytest.mark.parametrize("row, assignment", [
    ({"ignored": 1, "display_name": "Kid", "group_name": "Tablets"}, {"kind": "ignored"}),
    ({"ignored": 0, "display_name": "Kid", "user_id": 3, "group_name": "Tablets"},
     {"kind": "user", "id": 3, "label": "Kid"}),
    ({"ignored": 0, "display_name": None, "group_name": "Tablets", "group_id": 4},
     {"kind": "group", "id": 4, "label": "Tablets"}),
    ({"ignored": 0, "display_name": None, "group_name": None}, {"kind": "none"}),
])
def test_a_stale_devices_assignment(row, assignment):
    assert StaleDevicesCard._assignment(row) == assignment


# ---- review fixes (internal #463) ----

@pytest.mark.parametrize("stored", ["gate\n", "gate\nacl x", "a,DNS:evil.example", "-gate", "GATE"],
                         ids=["trailing-newline", "newline", "comma", "hyphen", "upper-case"])
def test_a_stored_prefix_that_isnt_one_dns_label_reads_as_the_default(conn, stored):
    db.set_setting(conn, "optigate_hostname_prefix", stored)
    assert db.optigate_hostname(conn) == f"{db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX}{db.OPTIGATE_HOSTNAME_SUFFIX}"


@pytest.mark.parametrize("org", ["Home+CN=evil", r"Home\CN=evil", "Home\nCN=evil"], ids=["plus", "backslash", "newline"])
def test_regenerate_refuses_a_subject_that_could_add_fields(store, org):
    with pytest.raises(ServiceError) as caught:
        store[1].regenerate(org, "Home CA")
    assert caught.value.code == "settings.ca.no_slash"


@needs_openssl
def test_a_subject_that_spells_the_extensions_doesnt_make_a_ca(tmp_path):
    """internal #463: the checks read `openssl x509 -text`, so a subject holding
    "CA:TRUE" and "Certificate Sign" passed a leaf certificate."""
    cert_path, key_path = tmp_path / "leaf_cert.pem", tmp_path / "leaf_key.pem"
    subprocess.run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-x509", "-days", "1",
                    "-keyout", str(key_path), "-out", str(cert_path),
                    "-subj", "/O=CA:TRUE, Certificate Sign/CN=leaf",
                    "-addext", "basicConstraints=critical,CA:FALSE"], check=True, capture_output=True)
    assert CaPair(cert_path.read_bytes(), key_path.read_bytes()).problem()[0] == "settings.ca.not_ca"


def test_a_backup_that_unpacks_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(settings_restore, "BACKUP_UNPACKED_MAX_BYTES", 100)
    with pytest.raises(ServiceError) as caught:
        OpenedBackup.read(_zip(**{"ca_cert.pem": b"C" * 101}), "")
    assert caught.value.code == "settings.restore.too_large"
