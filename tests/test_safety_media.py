"""The photos safety scanning sends to the box (internal #534 slice 2f,
the internal design notes 4.7, 7.1, 7.2): taken only for a weapons or
drugs alert and once, encrypted as they arrive, destroyed with their alert,
and (the canary) never left readable anywhere."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import sqlite3
import threading
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from waitress.adjustments import Adjustments

import backup
import dashboard
import db
import safety_sweep
from deploy_copy import DeployCopy
from services import safety_media, safety_vault
from services.result import ServiceError
from services.safety_media import PART_BYTES, SafetyMedia
from services.safety_vault import SafetyVault
from test_managed_devices import (  # noqa: F401 -- fixtures
    API, Phone, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from test_plain_photo import FINISH, HEADER, JPEG, SIGNATURE, chunk
from test_safety_findings import _alert, sender  # noqa: F401 -- fixture

MARKER = b"OPTIGATE-CANARY-7f3a91"
HEADER_ROOM = 64 * 1024


@pytest.fixture(autouse=True)
def volumes(tmp_path, monkeypatch):
    media, keys = tmp_path / "safety-media", tmp_path / "safety-keys"
    media.mkdir()
    keys.mkdir()
    monkeypatch.setattr(safety_vault, "MEDIA", media)
    monkeypatch.setattr(safety_vault, "KEYS", keys)
    return media, keys


@pytest.fixture
def scanning(enrolled, signed_in, sender):
    device, phone = enrolled
    assert signed_in.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": True}).status_code == 200
    return device, phone


def _photo(parts: int = 1) -> bytes:
    """A PNG with the marker readable in it, filling `parts` parts."""
    filler = MARKER + bytes((parts - 1) * PART_BYTES)
    return SIGNATURE + HEADER + chunk(b"IDAT", filler + zlib.compress(b"")) + FINISH


def _report(phone, phone_id="m-1", kind="other_flag", category="weapons"):
    response = phone.send("POST", "/safety/alerts", {"alerts": [_alert(phone_id, kind=kind, category=category)]})
    assert response.status_code == 200, response.get_json()


def _announce(phone, photo: bytes, phone_id="m-1", **changes):
    return phone.send("POST", f"/safety/media/{phone_id}", {
        "size_bytes": len(photo), "sha256": hashlib.sha256(photo).hexdigest(), "rotation": 6, **changes})


def _part(phone, index: int, data: bytes, phone_id="m-1", signer=None):
    path = f"{API}/safety/media/{phone_id}/{index}"
    return phone.client.put(path, data=data, headers=(signer or phone).headers("PUT", path, data),
                            content_type="application/octet-stream", environ_base={"REMOTE_ADDR": phone.address})


def _upload(phone, photo: bytes, phone_id="m-1"):
    response = _announce(phone, photo, phone_id)
    if response.status_code != 200:
        return response
    for index in range(response.get_json()["parts"]):
        response = _part(phone, index, photo[index * PART_BYTES:(index + 1) * PART_BYTES], phone_id)
    return response


def _row(phone_id="m-1") -> dict | None:
    row = _with_conn(lambda conn: conn.execute(
        "SELECT s.* FROM managed_safety_media s JOIN managed_safety_alerts a ON a.id = s.alert_id "
        "WHERE a.phone_alert_id = ?", (phone_id,)).fetchone())
    return dict(row) if row else None


def _code(response) -> str:
    return response.get_json()["error"]["code"]


def _files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def _forms(secret: bytes) -> list[bytes]:
    """The ways a secret could show up readable."""
    return [secret, base64.b64encode(secret).rstrip(b"="), secret.hex().encode("ascii")]


def _holding(folder: Path, secret: bytes) -> list[str]:
    return [str(path) for path in _files(folder) if any(form in path.read_bytes() for form in _forms(secret))]


@pytest.mark.parametrize("category", ["weapons", "drugs"])
def test_a_photo_is_kept_and_opens_to_the_same_bytes(scanning, category):
    _device, phone = scanning
    photo = _photo(parts=3)
    _report(phone, category=category)

    response = _upload(phone, photo)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["stored"] is True
    row = _row()
    assert (row["content_type"], row["rotation"], row["sha256"]) == ("image/png", 6, None)
    assert SafetyVault().open(row["token"], 3) == photo


def test_a_jpeg_is_kept_too(scanning):
    _device, phone = scanning
    _report(phone)

    assert _upload(phone, JPEG).get_json()["stored"] is True
    assert _row()["content_type"] == "image/jpeg"


@pytest.mark.parametrize("kind, category", [
    pytest.param("sexual_path", "nudity", id="sexual-path"),
    pytest.param("sexual_path", "weapons", id="sexual-path-named-weapons"),
    pytest.param("other_flag", "violence", id="violence"),
    pytest.param("other_flag", "nudity", id="nudity"),
])
def test_no_photo_is_taken_for_any_other_alert(scanning, volumes, kind, category):
    _device, phone = scanning
    _report(phone, kind=kind, category=category)

    announced = _announce(phone, _photo())
    part = _part(phone, 0, _photo())

    assert (announced.status_code, _code(announced)) == (403, "managed.safety.no_media_wanted")
    assert (part.status_code, _code(part)) == (403, "managed.safety.no_media_wanted")
    assert [_files(folder) for folder in volumes] == [[], []]


def test_no_photo_is_taken_for_an_alert_the_phone_never_sent(scanning):
    _device, phone = scanning

    assert _code(_announce(phone, _photo())) == "managed.safety.no_media_wanted"


def test_no_photo_is_taken_for_another_phones_alert(scanning):
    """The same alert id, held for another phone."""
    device, phone = scanning
    _report(phone)

    def give_to_another_phone(conn):
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")]
        mine = dict(conn.execute("SELECT * FROM managed_devices WHERE device_id = ?", (device,)).fetchone())
        other = conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:99', ?)",
                             (db.now_iso(),)).lastrowid
        copied = {**mine, "id": mine["id"] + 1, "device_id": other, "signing_key": "another phone's key"}
        conn.execute(f"INSERT INTO managed_devices ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                     [copied[column] for column in columns])
        conn.execute("UPDATE managed_safety_alerts SET managed_device_id = ?", (copied["id"],))

    _with_conn(give_to_another_phone)

    assert _code(_announce(phone, _photo())) == "managed.safety.no_media_wanted"


def test_no_photo_is_taken_while_scanning_is_off(scanning, signed_in):
    device, phone = scanning
    _report(phone)
    signed_in.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": False})

    assert _code(_announce(phone, _photo())) == "managed.safety.not_scanning"


def test_a_part_must_be_signed_by_the_phone(scanning, api_client):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo())
    other = Phone(api_client)
    other.sent_ms = phone.sent_ms + 1000

    assert _part(phone, 0, _photo(), signer=other).status_code == 401
    assert _row()["next_part"] == 0


def test_a_photo_is_taken_once(scanning):
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())

    assert _code(_announce(phone, _photo())) == "managed.safety.media_received"
    assert _code(_part(phone, 0, _photo())) == "managed.safety.media_received"


def test_a_destroyed_photo_is_never_taken_again(scanning, volumes):
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())

    _with_conn(lambda conn: SafetyMedia(conn).destroy(_row()["alert_id"]))

    assert [_files(folder) for folder in volumes] == [[], []]
    assert _row()["token"] is None
    assert _code(_announce(phone, _photo())) == "managed.safety.media_received"


def test_an_interrupted_upload_goes_on_where_it_was(scanning):
    _device, phone = scanning
    photo = _photo(parts=3)
    _report(phone)
    _announce(phone, photo)
    _part(phone, 0, photo[:PART_BYTES])

    assert _announce(phone, photo).get_json()["next"] == 1
    again = _part(phone, 0, photo[:PART_BYTES])
    assert (_code(again), again.get_json()["error"]["params"]["next"]) == ("managed.safety.media_part", 1)


def test_a_photo_complete_but_not_finished_is_finished_at_the_next_try(scanning, monkeypatch):
    _device, phone = scanning
    _report(phone)
    opened = SafetyVault.open_part

    def failing(*_args):
        raise ServiceError("managed.safety.no_vault", "x", status=503)

    monkeypatch.setattr(SafetyVault, "open_part", failing)
    assert _upload(phone, _photo()).status_code == 503
    assert _row()["stored_at"] is None

    monkeypatch.setattr(SafetyVault, "open_part", opened)
    assert _announce(phone, _photo()).get_json()["stored"] is True
    assert _row()["stored_at"] is not None


def test_another_photo_cant_replace_the_one_being_received(scanning):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo(parts=2))

    assert _code(_announce(phone, _photo())) == "managed.safety.media_differs"


@pytest.mark.parametrize("index, size", [
    pytest.param(1, PART_BYTES, id="out-of-order"),
    pytest.param(0, PART_BYTES - 1, id="too-small"),
    pytest.param(0, 0, id="empty"),
])
def test_only_the_expected_part_is_taken(scanning, index, size):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo(parts=3))

    assert _code(_part(phone, index, bytes(size))) == "managed.safety.media_part"


def test_a_part_over_the_limit_is_refused(scanning):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo(parts=3))

    assert _part(phone, 0, bytes(PART_BYTES + 1)).status_code == 413
    assert _row()["next_part"] == 0


@pytest.mark.parametrize("photo", [
    pytest.param(JPEG + b"ftypmp42", id="video-after-it"),
    pytest.param(b"GIF89a" + bytes(64), id="gif"),
])
def test_a_file_that_isnt_a_plain_photo_is_destroyed(scanning, volumes, photo):
    _device, phone = scanning
    _report(phone)

    refused = _upload(phone, photo)

    assert (refused.status_code, _code(refused)) == (400, "managed.safety.media_refused")
    assert [_files(folder) for folder in volumes] == [[], []]


def test_a_photo_other_than_the_one_announced_is_destroyed(scanning, volumes):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo(), sha256="0" * 64)

    assert _code(_part(phone, 0, _photo())) == "managed.safety.media_refused"
    assert [_files(folder) for folder in volumes] == [[], []]


@pytest.mark.parametrize("changes", [
    pytest.param({"size_bytes": 0}, id="no-size"),
    pytest.param({"size_bytes": safety_media.MAX_PHOTO_BYTES + 1}, id="too-large"),
    pytest.param({"sha256": "x"}, id="no-hash"),
    pytest.param({"rotation": 0}, id="rotation-0"),
    pytest.param({"rotation": 9}, id="rotation-9"),
])
def test_a_bad_announcement_is_refused(scanning, changes):
    _device, phone = scanning
    _report(phone)

    assert _announce(phone, _photo(), **changes).status_code == 400
    assert _row() is None


def test_the_oldest_photo_makes_room(scanning):
    _device, phone = scanning
    photo = _photo()
    for phone_id in ("m-1", "m-2"):
        _report(phone, phone_id)
        _upload(phone, photo, phone_id)
    _report(phone, "m-3")

    def announce(conn):
        media = SafetyMedia(conn, max_total_bytes=2 * len(photo))
        managed_id = conn.execute("SELECT id FROM managed_devices").fetchone()[0]
        announced = safety_media.Announced(len(photo), hashlib.sha256(photo).hexdigest(), 1)
        return media.begin(managed_id, 0, "m-3", announced)

    _with_conn(announce)

    assert _row("m-1")["token"] is None and _row("m-2")["token"] is not None


def test_a_photo_goes_with_its_alert_after_14_days_without_the_phone(scanning, volumes):
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())
    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET received_at = ?",
                                         (db.iso_secs_ago(15 * 24 * 60 * 60),)))

    stop = threading.Event()
    stop.set()
    safety_sweep.start(stop_event=stop).join(timeout=30)

    assert _row() is None
    assert [_files(folder) for folder in volumes] == [[], []]


def test_a_photo_goes_with_the_phones_management(scanning, volumes):
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())

    _with_conn(lambda conn: conn.execute("DELETE FROM managed_devices"))
    _with_conn(lambda conn: SafetyMedia(conn).sweep())

    assert [_files(folder) for folder in volumes] == [[], []]


def test_an_upload_never_finished_is_destroyed_after_72_hours(scanning, volumes):
    _device, phone = scanning
    _report(phone)
    _announce(phone, _photo(parts=2))
    _part(phone, 0, _photo(parts=2)[:PART_BYTES])

    later = datetime.now(timezone.utc) + timedelta(hours=73)
    _with_conn(lambda conn: SafetyMedia(conn, now=lambda: later).sweep())

    assert [_files(folder) for folder in volumes] == [[], []]


def test_the_sweep_leaves_a_photo_and_an_upload_under_way(scanning):
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())
    _report(phone, "m-2")
    _announce(phone, _photo(parts=2), "m-2")

    _with_conn(lambda conn: SafetyMedia(conn).sweep())

    assert SafetyVault().open(_row()["token"], 1) == _photo()
    assert _row("m-2")["token"] in SafetyVault().tokens()


def test_the_key_is_destroyed_before_the_photo(scanning, volumes, monkeypatch):
    media, keys = volumes
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())

    def stopped(_path):
        raise OSError("stopped half way")

    monkeypatch.setattr(safety_vault.shutil, "rmtree", stopped)
    with pytest.raises(OSError):
        SafetyVault().destroy(_row()["token"])

    assert _files(keys) == [] and _files(media) != []


def test_a_part_moved_to_another_place_or_changed_doesnt_open(scanning, volumes):
    media, _keys = volumes
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo(parts=2))
    folder = media / _row()["token"]
    first, second = (folder / "0").read_bytes(), (folder / "1").read_bytes()

    (folder / "0").write_bytes(second)
    (folder / "1").write_bytes(first)

    with pytest.raises(ServiceError):
        SafetyVault().open(_row()["token"], 2)


def test_either_volume_alone_opens_nothing(scanning, volumes):
    _media, keys = volumes
    _device, phone = scanning
    _report(phone)
    _upload(phone, _photo())
    token = _row()["token"]

    (keys / f"{token}.key").unlink()

    with pytest.raises(ServiceError):
        SafetyVault().open(token, 1)


def test_a_part_never_reaches_a_temporary_file():
    """waitress writes a larger request body to disk."""
    options = dashboard._waitress_options("127.0.0.1", 8788)

    assert PART_BYTES + HEADER_ROOM <= Adjustments(**options).inbuf_overflow


def test_the_canary_is_nowhere_readable(scanning, volumes, tmp_path, caplog, signed_in):
    """The marker goes through upload, storage, every kind of copy and deletion (design note 7.2)."""
    media, keys = volumes
    device, phone = scanning
    photo = _photo(parts=2)

    with caplog.at_level(logging.DEBUG):
        _report(phone)
        assert _upload(phone, photo).get_json()["stored"] is True
        signed_in.get("/api/v1/safety-alerts")

        token = _row()["token"]
        wrapped = (keys / f"{token}.key").read_bytes()
        copy = DeployCopy(Path(db.DB_PATH), "pre-canary").make()
        exported = json.dumps(_with_conn(backup.export_config), default=str).encode()
        assert _holding(tmp_path, MARKER) == [] and _holding(Path(db.DB_PATH).parent, MARKER) == []

        _with_conn(lambda conn: SafetyMedia(conn).destroy(_row()["alert_id"]))

    assert _holding(Path(db.DB_PATH).parent, MARKER) == []
    assert _holding(tmp_path, MARKER) == []
    assert [path for folder in (media, keys, Path(db.DB_PATH).parent) for path in _holding(folder, wrapped)] == []
    assert MARKER not in exported and token.encode() not in exported
    assert token.encode() not in copy.read_bytes()
    assert MARKER.decode() not in caplog.text and token not in caplog.text


def test_the_canary_search_finds_a_marker_that_is_there(tmp_path):
    for form in _forms(MARKER):
        (tmp_path / "leak").write_bytes(b"before" + form + b"after")
        assert _holding(tmp_path, MARKER)


def test_a_deploy_copy_leaves_out_the_safety_rows_even_deleted_ones(scanning):
    _device, phone = scanning
    for number in range(40):
        _report(phone, f"gone-{number}")

    def delete_without_wiping(conn):
        """Debian's SQLite wipes deleted rows by default; others leave them in free pages."""
        conn.execute("PRAGMA secure_delete=OFF")
        conn.execute("DELETE FROM managed_safety_alerts")

    _with_conn(delete_without_wiping)
    _report(phone, "still-here-1")
    _with_conn(lambda conn: conn.execute("PRAGMA wal_checkpoint(TRUNCATE)"))
    assert b"gone-1" in Path(db.DB_PATH).read_bytes()

    path = DeployCopy(Path(db.DB_PATH), "pre-test").make()

    copy = sqlite3.connect(path)
    try:
        assert copy.execute("SELECT COUNT(*) FROM managed_safety_alerts").fetchone()[0] == 0
        assert copy.execute("SELECT COUNT(*) FROM managed_devices").fetchone()[0] == 1
    finally:
        copy.close()
    assert b"gone-" not in path.read_bytes() and b"still-here-1" not in path.read_bytes()
    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_safety_alerts").fetchone()[0]) == 1


def test_a_deploy_copy_never_overwrites_and_leaves_nothing_when_it_fails(scanning, monkeypatch):
    database = Path(db.DB_PATH)
    first = DeployCopy(database, "pre-test").make()
    with pytest.raises(FileExistsError):
        DeployCopy(database, "pre-test").make()
    assert first.exists()

    def stopped(_self):
        raise RuntimeError("stopped")

    monkeypatch.setattr(DeployCopy, "_leave_out", stopped)
    with pytest.raises(RuntimeError):
        DeployCopy(database, "pre-other").make()
    assert list(database.parent.glob("*pre-other*")) == []


@pytest.mark.parametrize("label", ["", "../x", "a/b", "a b"])
def test_a_deploy_copy_stays_beside_the_database(label):
    with pytest.raises(ValueError):
        DeployCopy(Path("optigate.db"), label)


def test_the_photos_table_is_never_in_a_backup(enrolled):
    assert "managed_safety_media" in backup.EXCLUDED_TABLES
