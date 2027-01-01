"""What counts as one plain photo (internal #534 slice 2f, the internal design notes
4.7): only the listed parts, so metadata, second images and videos are refused."""
from __future__ import annotations

import zlib

import pytest

from services.plain_photo import NotPlain, PlainPhoto

BYTE_VALUES = 256


def segment(marker: int, payload: bytes) -> bytes:
    return bytes((255, marker)) + (len(payload) + 2).to_bytes(2, "big") + payload


START = bytes((255, 216))
END = bytes((255, 217))
TABLES = segment(219, bytes((0,)) + bytes(64))
FRAME = segment(192, bytes((8, 0, 16, 0, 16, 1, 1, 17, 0)))
CODES = segment(196, bytes((0,)) + bytes((1,)) + bytes(15) + bytes((5,)))
SCAN = segment(218, bytes((1, 1, 0, 0, 63, 0)))
PICTURE = bytes((12, 34, 255, 0, 56, 255, 208, 78))
ADOBE = segment(238, b"Adobe" + bytes(7))
JPEG = START + TABLES + FRAME + CODES + SCAN + PICTURE + END


def chunk(kind: bytes, payload: bytes) -> bytes:
    return len(payload).to_bytes(4, "big") + kind + payload + zlib.crc32(kind + payload).to_bytes(4, "big")


SIGNATURE = bytes((137, 80, 78, 71, 13, 10, 26, 10))
HEADER = chunk(b"IHDR", (16).to_bytes(4, "big") + (16).to_bytes(4, "big") + bytes((8, 0, 0, 0, 0)))
PIXELS = chunk(b"IDAT", zlib.compress(bytes(17 * 16)))
FINISH = chunk(b"IEND", b"")
PNG = SIGNATURE + HEADER + PIXELS + FINISH


@pytest.mark.parametrize("data, content_type", [
    pytest.param(JPEG, "image/jpeg", id="jpeg"),
    pytest.param(START + ADOBE + JPEG[2:], "image/jpeg", id="jpeg-adobe-colour"),
    pytest.param(START + segment(221, bytes(2)) + JPEG[2:], "image/jpeg", id="jpeg-restart-interval"),
    pytest.param(JPEG[:-2] + SCAN + PICTURE + END, "image/jpeg", id="jpeg-two-scans"),
    pytest.param(PNG, "image/png", id="png"),
    pytest.param(SIGNATURE + HEADER + chunk(b"PLTE", bytes(3)) + chunk(b"tRNS", bytes(1)) + PIXELS + PIXELS + FINISH,
                 "image/png", id="png-palette"),
])
def test_a_plain_photo_passes(data, content_type):
    assert PlainPhoto(data).content_type() == content_type


@pytest.mark.parametrize("data", [
    pytest.param(b"", id="empty"),
    pytest.param(START, id="start-only"),
    pytest.param(START + segment(225, b"Exif\0\0" + bytes(20)) + JPEG[2:], id="exif"),
    pytest.param(START + segment(225, b"http://ns.adobe.com/xap/1.0/\0<x/>") + JPEG[2:], id="xmp"),
    pytest.param(START + segment(224, b"JFIF\0" + bytes(9)) + JPEG[2:], id="jfif"),
    pytest.param(START + segment(226, b"MPF\0" + bytes(20)) + JPEG[2:], id="multi-picture"),
    pytest.param(START + segment(226, b"ICC_PROFILE\0" + bytes(20)) + JPEG[2:], id="colour-profile"),
    pytest.param(START + segment(254, b"comment") + JPEG[2:], id="comment"),
    pytest.param(START + segment(238, b"Adobe" + bytes(40)) + JPEG[2:], id="adobe-with-more"),
    pytest.param(START + segment(219, bytes((0,)) + bytes(64) + b"hidden") + JPEG[2:], id="table-with-more"),
    pytest.param(START + segment(196, bytes((0, 1)) + bytes(15) + b"xx") + JPEG[2:], id="codes-with-more"),
    pytest.param(START + segment(221, b"hidden") + JPEG[2:], id="interval-with-more"),
    pytest.param(JPEG + bytes((0, 0, 0, 24)) + b"ftypmp42", id="motion-photo-video"),
    pytest.param(JPEG + JPEG, id="second-jpeg-after"),
    pytest.param(JPEG[:-2] + JPEG[2:], id="second-frame"),
    pytest.param(JPEG[:-2], id="no-end"),
    pytest.param(JPEG[:40], id="cut-short"),
    pytest.param(START + TABLES + FRAME + CODES + END, id="no-picture"),
    pytest.param(START + TABLES + CODES + SCAN + PICTURE + END, id="no-frame"),
    pytest.param(SIGNATURE + HEADER + chunk(b"eXIf", bytes(8)) + PIXELS + FINISH, id="png-exif"),
    pytest.param(SIGNATURE + HEADER + chunk(b"acTL", bytes(8)) + PIXELS + FINISH, id="apng"),
    pytest.param(SIGNATURE + HEADER + chunk(b"tEXt", b"a\0b") + PIXELS + FINISH, id="png-text"),
    pytest.param(SIGNATURE + HEADER + PIXELS + chunk(b"fdAT", bytes(8)) + FINISH, id="apng-frame"),
    pytest.param(SIGNATURE + PIXELS + HEADER + FINISH, id="png-out-of-order"),
    pytest.param(SIGNATURE + HEADER + HEADER + PIXELS + FINISH, id="png-two-headers"),
    pytest.param(SIGNATURE + HEADER + FINISH, id="png-no-picture"),
    pytest.param(PNG + b"more", id="png-something-after"),
    pytest.param(PNG[:-4] + bytes(4), id="png-bad-checksum"),
    pytest.param(SIGNATURE + HEADER + PIXELS + chunk(b"IEND", b"x"), id="png-end-with-data"),
    pytest.param(b"GIF89a" + bytes(40), id="gif"),
    pytest.param(b"RIFF" + bytes(4) + b"WEBP" + bytes(40), id="webp"),
    pytest.param(bytes((0, 0, 0, 24)) + b"ftypheic" + bytes(40), id="heic"),
])
def test_anything_else_is_refused(data):
    with pytest.raises(NotPlain):
        PlainPhoto(data).content_type()


@pytest.mark.parametrize("original", [pytest.param(JPEG, id="jpeg"), pytest.param(PNG, id="png")])
def test_a_damaged_file_is_judged_never_a_crash(original):
    for at in range(len(original)):
        for value in (0, 1, 127, 192, 218, 255):
            damaged = original[:at] + bytes((value % BYTE_VALUES,)) + original[at + 1:]
            try:
                PlainPhoto(damaged).content_type()
            except NotPlain:
                pass
        with pytest.raises(NotPlain):
            PlainPhoto(original[:at]).content_type()
