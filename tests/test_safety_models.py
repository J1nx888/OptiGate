"""Safety scanning's model files (internal #534, the internal design notes 4.9
and 7.1): the box serves only the files its models volume's shipped.json
names for the box, by SHA-256 and only as shipped, to an enrolled phone
with scanning on, with ranges so a download can resume."""
from __future__ import annotations

import hashlib
import json

import pytest

from services import safety_models
from services.safety_models import SafetyModels
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

MODEL = b"model bytes " * 100
APK_FILE = b"apk only"
PART_START, PART_END = 10, 19


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A models folder with one box file and one APK file, and the shipped.json naming them."""
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / _digest(MODEL)).write_bytes(MODEL)
    (folder / _digest(APK_FILE)).write_bytes(APK_FILE)

    shipped = folder / "shipped.json"
    shipped.write_text(json.dumps({"release": "models-1", "files": [
        {"file": "siglip.onnx", "model": "siglip", "where": "box", "bytes": len(MODEL), "sha256": _digest(MODEL)},
        {"file": "marqo.onnx", "model": "marqo", "where": "apk", "bytes": len(APK_FILE), "sha256": _digest(APK_FILE)},
    ]}))

    monkeypatch.setattr(safety_models, "SHIPPED", shipped)
    monkeypatch.setattr(safety_models, "FOLDER", folder)
    monkeypatch.setattr(SafetyModels, "_checked", {})
    return folder


@pytest.fixture
def scanning(enrolled):
    device, phone = enrolled
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET safety_scan = 1 WHERE device_id = ?", (device,)))
    return phone


def _get(phone, digest: str, **headers):
    return phone.send("GET", f"/safety/models/{digest}", front=headers or None)


def test_a_phone_scanning_gets_the_file(box, scanning):
    response = _get(scanning, _digest(MODEL))

    assert response.status_code == 200
    assert response.data == MODEL
    assert response.headers["Accept-Ranges"] == "bytes"


def test_a_download_resumes_from_where_it_stopped(box, scanning):
    response = _get(scanning, _digest(MODEL), Range=f"bytes={PART_START}-{PART_END}")

    assert response.status_code == 206
    assert response.data == MODEL[PART_START:PART_END + 1]


def test_with_scanning_off_nothing_is_served(box, enrolled):
    _device, phone = enrolled

    assert _get(phone, _digest(MODEL)).status_code == 403


def test_a_stranger_gets_nothing(box, ready, api_client):
    assert Phone(api_client).send("GET", f"/safety/models/{_digest(MODEL)}").status_code == 403


@pytest.mark.parametrize("digest", [
    pytest.param(_digest(APK_FILE), id="an-apk-file"),
    pytest.param("shipped.json", id="the-manifest"),
    pytest.param(_digest(b"never shipped"), id="not-shipped"),
    pytest.param("../shipped.json", id="a-path"),
    pytest.param("ABC", id="not-a-digest"),
])
def test_only_the_box_files_it_ships_are_served(box, scanning, digest):
    assert _get(scanning, digest).status_code == 404


def test_a_file_changed_since_it_was_installed_is_refused(box, scanning):
    (box / _digest(MODEL)).write_bytes(b"tampered" + MODEL[len(b"tampered"):])

    assert _get(scanning, _digest(MODEL)).status_code == 404


def test_a_shipped_file_not_yet_installed_is_missing(box, scanning):
    (box / _digest(MODEL)).unlink()

    assert _get(scanning, _digest(MODEL)).status_code == 404


def test_the_set_is_read_from_the_volume_by_default():
    assert safety_models.SHIPPED == safety_models.FOLDER / "shipped.json"


def test_a_volume_without_its_shipped_json_serves_nothing(box, scanning):
    (box / "shipped.json").unlink()

    assert _get(scanning, _digest(MODEL)).status_code == 404
