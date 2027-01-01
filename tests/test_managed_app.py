"""Phase 2 of protection away from home, slice 2's box side (internal #214,
the internal design notes, "Updates"): a parent uploads the
signed OptiGate app, and managed phones fetch it.

The APKs in tests/fixtures/managed_app/ are real but tiny: a manifest
and nothing else, built with aapt2 and signed with apksigner using two
throwaway test keys (A and B); expected.json holds what apksigner and
aapt2 said about them.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from services.managed_app import ApkFile, AppReleases
from services.result import ServiceError
from test_managed_devices import Phone, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401 -- fixtures

FIXTURES = Path(__file__).parent / "fixtures" / "managed_app"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text())
UPLOAD = "/api/v1/away-from-home/app"


def _apk(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _upload(client, name: str, data: bytes | None = None):
    body = {"apk": (io.BytesIO(_apk(name) if data is None else data), name)}
    return client.post(UPLOAD, data=body, content_type="multipart/form-data")


# --- reading an APK -------------------------------------------------------

def test_reads_the_package_version_and_signer():
    apk = ApkFile.read(_apk("app-v7-a.apk"))

    assert apk.package == "org.optigate.app"
    assert apk.version_code == 7
    assert apk.version_name == "0.1.7"
    assert apk.signer_sha256 == EXPECTED["signer_a"]


def test_reads_a_v2_signature_too():
    """apksigner signs v3 only for Android 11 and later; an older setting signs v2."""
    assert ApkFile.read(_apk("app-v7-a-v2.apk")).signer_sha256 == EXPECTED["signer_a"]


def test_two_keys_give_two_signers():
    assert ApkFile.read(_apk("app-v9-b.apk")).signer_sha256 == EXPECTED["signer_b"]
    assert EXPECTED["signer_a"] != EXPECTED["signer_b"]


@pytest.mark.parametrize("data, text", [
    (b"", "Choose"),
    (b"not a zip at all", "isn't an Android app"),
])
def test_refuses_what_isnt_an_apk(data, text):
    with pytest.raises(ServiceError, match=text):
        ApkFile.read(data)


def test_refuses_an_unsigned_apk():
    with pytest.raises(ServiceError, match="isn't signed"):
        ApkFile.read(_apk("unsigned.apk"))


def test_refuses_a_cut_short_apk():
    data = _apk("app-v7-a.apk")

    with pytest.raises(ServiceError):
        ApkFile.read(data[: len(data) // 2])



def _zip_marked(at_local: int, at_central: int, value: int) -> bytes:
    """A zip holding a manifest, with one byte of its local and central
    headers set: the encryption flag, or the compression method."""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("AndroidManifest.xml", b"x" * 100)
    data = bytearray(archive.getvalue())
    data[at_local] |= value
    data[data.find(b"PK") + at_central] |= value

    return bytes(data)


@pytest.mark.parametrize("data", [
    pytest.param(_zip_marked(6, 8, 0x01), id="encrypted"),
    pytest.param(_zip_marked(8, 10, 0x63), id="unknown-compression"),
])
def test_a_zip_it_cant_unpack_is_refused_not_a_crash(data):
    """zipfile raises RuntimeError or NotImplementedError for these, which were a 500 (internal #463)."""
    with pytest.raises(ServiceError, match="isn't an Android app"):
        ApkFile.read(data)


# --- uploading ------------------------------------------------------------


def test_the_upload_alone_takes_more_than_the_dashboards_request_limit(signed_in, monkeypatch):
    """The app is over the dashboard's 64 MB limit (internal #534); every other request keeps it."""
    small = 1000
    monkeypatch.setitem(signed_in.client.application.config, "MAX_CONTENT_LENGTH", small)

    response = _upload(signed_in, "app.apk", b"x" * (small * 4))

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "managed.app.not_apk"
    other = {"csv_file": (io.BytesIO(b"x" * (small * 4)), "devices.csv")}
    assert signed_in.post("/api/v1/devices/import", data=other, content_type="multipart/form-data").status_code == 413

def test_an_upload_is_kept_and_shown(signed_in):
    response = _upload(signed_in, "app-v7-a.apk")

    assert response.status_code == 200, response.get_json()
    app = signed_in.get("/api/v1/away-from-home").get_json()["app"]
    assert app["version_code"] == 7
    assert app["version_name"] == "0.1.7"
    assert app["signer_sha256"] == EXPECTED["signer_a"]
    assert app["sha256"] == hashlib.sha256(_apk("app-v7-a.apk")).hexdigest()


def test_nothing_uploaded_shows_none(signed_in):
    assert signed_in.get("/api/v1/away-from-home").get_json()["app"] is None


def test_a_newer_version_with_the_same_key_replaces_it(signed_in):
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200
    assert _upload(signed_in, "app-v9-a.apk").status_code == 200

    assert signed_in.get("/api/v1/away-from-home").get_json()["app"]["version_code"] == 9


def test_refuses_the_same_or_an_older_version(signed_in):
    assert _upload(signed_in, "app-v9-a.apk").status_code == 200

    response = _upload(signed_in, "app-v7-a.apk")

    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "managed.app.not_newer"
    assert signed_in.get("/api/v1/away-from-home").get_json()["app"]["version_code"] == 9


def test_refuses_another_signing_key(signed_in):
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200

    response = _upload(signed_in, "app-v9-b.apk")

    assert response.status_code == 400
    assert "different key" in response.get_json()["error"]["text"]


def test_refuses_another_app(signed_in):
    response = _upload(signed_in, "other-a.apk")

    assert response.status_code == 400
    assert "not the OptiGate app" in response.get_json()["error"]["text"]


def test_refuses_no_file(signed_in):
    response = signed_in.post(UPLOAD, data={}, content_type="multipart/form-data")

    assert response.status_code == 400


def test_removing_it_lets_another_key_in(signed_in):
    assert _upload(signed_in, "app-v9-a.apk").status_code == 200
    assert signed_in.delete(UPLOAD).status_code == 200

    assert signed_in.get("/api/v1/away-from-home").get_json()["app"] is None
    assert _upload(signed_in, "app-v7-a.apk", _apk("app-v9-b.apk")).status_code == 200


def test_the_file_is_written_whole(signed_in, tmp_path):
    import db

    assert _upload(signed_in, "app-v7-a.apk").status_code == 200

    directory = db.DB_PATH.parent / AppReleases.DIRECTORY_NAME
    assert (directory / AppReleases.FILE_NAME).read_bytes() == _apk("app-v7-a.apk")
    assert not list(directory.glob("*.partial"))



def test_two_uploads_at_once_are_checked_one_after_the_other(signed_in, monkeypatch):
    """A second upload that lands while the first is being written is what
    the first is checked against, so an older APK can't replace a newer
    one, and the file and the row always match (internal #463)."""
    import db

    stage = AppReleases._stage
    landed = []

    def stage_while_another_lands(self, data):
        staged = stage(self, data)
        if not landed:
            landed.append(True)
            AppReleases(db.get_conn()).upload(_apk("app-v9-a.apk"), "someone else")
        return staged

    monkeypatch.setattr(AppReleases, "_stage", stage_while_another_lands)

    response = _upload(signed_in, "app-v7-a.apk")

    assert response.status_code == 400
    assert "isn't newer" in response.get_json()["error"]["text"]
    directory = db.DB_PATH.parent / AppReleases.DIRECTORY_NAME
    assert (directory / AppReleases.FILE_NAME).read_bytes() == _apk("app-v9-a.apk")
    assert signed_in.get("/api/v1/away-from-home").get_json()["app"]["version_code"] == 9
    assert not list(directory.glob("*.partial"))


def test_signed_out_can_not_upload(api_client):
    assert _upload(api_client, "app-v7-a.apk").status_code == 401


# --- the phone's side -----------------------------------------------------

def test_a_phone_is_offered_the_release(signed_in, enrolled):
    _device_id, phone = enrolled
    assert phone.send("GET", "/app").get_json() == {"release": None}

    assert _upload(signed_in, "app-v7-a.apk").status_code == 200
    release = phone.send("GET", "/app").get_json()["release"]

    assert release == {
        "version_code": 7,
        "version_name": "0.1.7",
        "sha256": hashlib.sha256(_apk("app-v7-a.apk")).hexdigest(),
        "size": len(_apk("app-v7-a.apk")),
    }


def test_the_policy_says_which_version_is_on_offer(signed_in, enrolled):
    _device_id, phone = enrolled
    assert phone.send("GET", "/policy").get_json()["app"] is None

    assert _upload(signed_in, "app-v7-a.apk").status_code == 200

    assert phone.send("GET", "/policy").get_json()["app"] == 7
    assert phone.heartbeat().get_json()["policy"]["app"] == 7


def test_a_phone_downloads_the_apk(signed_in, enrolled):
    _device_id, phone = enrolled
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200

    response = phone.send("GET", "/app/apk")

    assert response.status_code == 200
    assert response.mimetype == "application/vnd.android.package-archive"
    assert response.data == _apk("app-v7-a.apk")
    assert response.headers["Cache-Control"] == "no-store"


def test_a_phone_downloads_the_apk_in_ranges(signed_in, enrolled):
    """The phone fetches it a piece at a time, so no request holds its work thread for long (internal #463)."""
    _device_id, phone = enrolled
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200
    whole = _apk("app-v7-a.apk")

    first = phone.send("GET", "/app/apk", front={"Range": "bytes=0-9"})
    rest = phone.send("GET", "/app/apk", front={"Range": f"bytes=10-{len(whole) - 1}"})

    assert (first.status_code, rest.status_code) == (206, 206)
    assert first.data + rest.data == whole
    assert first.headers["Accept-Ranges"] == "bytes"


def test_no_apk_before_an_upload(enrolled):
    _device_id, phone = enrolled
    assert phone.send("GET", "/app/apk").status_code == 404


def test_an_unknown_phone_gets_nothing(signed_in, ready, api_client):
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200
    stranger = Phone(api_client, address="10.214.0.9")

    assert stranger.send("GET", "/app").status_code == 403
    assert stranger.send("GET", "/app/apk").status_code == 403


def test_refuses_a_manifest_that_unpacks_huge():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("AndroidManifest.xml", b"\0" * (2 * 1024 * 1024))

    with pytest.raises(ServiceError, match="can't be read"):
        ApkFile.read(archive.getvalue())
