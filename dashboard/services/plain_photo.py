"""Whether a file is one plain photo and nothing else (internal #534 slice 2f,
the internal design notes 4.7): a JPEG or PNG whose whole structure is
made of the parts listed here. Anything not listed is refused, so EXIF, a
thumbnail, a motion photo's video, extra frames and anything after the
image's end never reach the box's store. The compressed picture itself is
not decoded.
"""
from __future__ import annotations

import zlib


class NotPlain(ValueError):
    """The file holds something a plain photo doesn't."""


class PlainJpeg:
    """One JPEG image: its frame, tables and scans, and Adobe's colour marker."""

    CONTENT_TYPE = "image/jpeg"
    START = bytes((255, 216))

    _MARK = 255
    _STUFFED = 0
    _END = 217
    _FRAMES = (192, 193, 194)
    _HUFFMAN = 196
    _RESTARTS = range(208, 216)
    _SCAN = 218
    _QUANTIZATION = 219
    _RESTART_INTERVAL = 221
    _ADOBE = 238

    _LENGTH_BYTES = 2
    _FRAME_FIXED = 6
    _FRAME_PER_COMPONENT = 3
    _COMPONENTS = (1, 3, 4)
    _SCAN_FIXED = 4
    _SCAN_PER_COMPONENT = 2
    _INTERVAL_BYTES = 2
    _ADOBE_BYTES = 12
    _ADOBE_NAME = b"Adobe"
    _TABLE_IDS = 4
    _TABLE_VALUES = 64
    _CODE_LENGTHS = 16
    _MOST_CODES = 256
    _NIBBLE = 16

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = len(self.START)
        self._frames = 0
        self._scans = 0

    def check(self) -> None:
        while (marker := self._marker()) != self._END:
            self._segment(marker, self._payload())
            if marker == self._SCAN:
                self._skip_scan()

        if self._at != len(self._data):
            raise NotPlain("something follows the image's end")
        if self._frames != 1 or self._scans == 0:
            raise NotPlain("not exactly one image")

    def _marker(self) -> int:
        pair = self._take(2)
        if pair[0] != self._MARK:
            raise NotPlain("a segment doesn't start with its marker")
        return pair[1]

    def _payload(self) -> bytes:
        length = int.from_bytes(self._take(self._LENGTH_BYTES), "big")
        if length < self._LENGTH_BYTES:
            raise NotPlain("a segment shorter than its own length")
        return self._take(length - self._LENGTH_BYTES)

    def _take(self, count: int) -> bytes:
        taken = self._data[self._at:self._at + count]
        if len(taken) != count:
            raise NotPlain("the file is cut short")
        self._at += count
        return taken

    def _segment(self, marker: int, payload: bytes) -> None:
        if marker in self._FRAMES:
            self._frame(payload)
        elif marker == self._SCAN:
            self._scan(payload)
        elif marker == self._QUANTIZATION:
            self._quantization(payload)
        elif marker == self._HUFFMAN:
            self._huffman(payload)
        elif marker == self._RESTART_INTERVAL:
            self._exactly(payload, self._INTERVAL_BYTES)
        elif marker == self._ADOBE and payload.startswith(self._ADOBE_NAME):
            self._exactly(payload, self._ADOBE_BYTES)
        else:
            raise NotPlain(f"a segment of type {marker} isn't part of a plain photo")

    def _frame(self, payload: bytes) -> None:
        self._frames += 1
        if len(payload) < self._FRAME_FIXED:
            raise NotPlain("a frame too short")
        height, width = int.from_bytes(payload[1:3], "big"), int.from_bytes(payload[3:5], "big")
        components = payload[5]
        if not height or not width or components not in self._COMPONENTS:
            raise NotPlain("a frame with no size or unknown components")
        self._exactly(payload, self._FRAME_FIXED + self._FRAME_PER_COMPONENT * components)

    def _scan(self, payload: bytes) -> None:
        self._scans += 1
        if not payload or not 1 <= payload[0] <= max(self._COMPONENTS):
            raise NotPlain("a scan with no components")
        self._exactly(payload, self._SCAN_FIXED + self._SCAN_PER_COMPONENT * payload[0])

    def _quantization(self, payload: bytes) -> None:
        at = 0
        while at < len(payload):
            precision, table = divmod(payload[at], self._NIBBLE)
            if precision > 1 or table >= self._TABLE_IDS:
                raise NotPlain("an unknown quantization table")
            at += 1 + self._TABLE_VALUES * (precision + 1)
        self._exactly(payload, at)

    def _huffman(self, payload: bytes) -> None:
        at = 0
        while at < len(payload):
            kind, table = divmod(payload[at], self._NIBBLE)
            codes = sum(payload[at + 1:at + 1 + self._CODE_LENGTHS])
            if kind > 1 or table >= self._TABLE_IDS or codes > self._MOST_CODES:
                raise NotPlain("an unknown Huffman table")
            at += 1 + self._CODE_LENGTHS + codes
        self._exactly(payload, at)

    @staticmethod
    def _exactly(payload: bytes, length: int) -> None:
        if len(payload) != length or not payload:
            raise NotPlain("a segment longer or shorter than what it holds")

    def _skip_scan(self) -> None:
        while True:
            mark = self._data.find(self._MARK, self._at)
            if mark < 0 or mark + 1 >= len(self._data):
                raise NotPlain("the file is cut short")
            following = self._data[mark + 1]
            if following != self._STUFFED and following not in self._RESTARTS:
                self._at = mark
                return
            self._at = mark + 2


class PlainPng:
    """One PNG image: its header, palette, transparency and pixel data."""

    CONTENT_TYPE = "image/png"
    START = bytes((137, 80, 78, 71, 13, 10, 26, 10))

    _HEADER = b"IHDR"
    _DATA = b"IDAT"
    _END = b"IEND"
    _ORDER = (_HEADER, b"PLTE", b"tRNS", _DATA, _END)
    _REPEATED = (_DATA,)
    _HEADER_BYTES = 13
    _WORD = 4

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = len(self.START)

    def check(self) -> None:
        kinds: list[bytes] = []
        while self._END not in kinds:
            kind, payload = self._chunk()
            self._allowed(kind, kinds)
            self._size(kind, payload)
            kinds.append(kind)

        if self._at != len(self._data):
            raise NotPlain("something follows the image's end")
        if kinds[0] != self._HEADER or self._DATA not in kinds:
            raise NotPlain("no header or no picture")

    def _chunk(self) -> tuple[bytes, bytes]:
        length = int.from_bytes(self._take(self._WORD), "big")
        kind = self._take(self._WORD)
        payload = self._take(length)
        if int.from_bytes(self._take(self._WORD), "big") != zlib.crc32(kind + payload):
            raise NotPlain("a chunk's checksum is wrong")
        return kind, payload

    def _take(self, count: int) -> bytes:
        taken = self._data[self._at:self._at + count]
        if len(taken) != count:
            raise NotPlain("the file is cut short")
        self._at += count
        return taken

    def _allowed(self, kind: bytes, before: list[bytes]) -> None:
        if kind not in self._ORDER:
            raise NotPlain("a chunk isn't part of a plain photo")
        if not before:
            return
        step = self._ORDER.index(kind) - self._ORDER.index(before[-1])
        if step < 0 or (step == 0 and kind not in self._REPEATED):
            raise NotPlain("a chunk out of order or repeated")

    def _size(self, kind: bytes, payload: bytes) -> None:
        if kind == self._END and payload:
            raise NotPlain("the end holds data")
        if kind == self._HEADER:
            width, height = payload[:self._WORD], payload[self._WORD:self._WORD * 2]
            if len(payload) != self._HEADER_BYTES or not any(width) or not any(height):
                raise NotPlain("a header with no size")


class PlainPhoto:
    """Tells which kind of plain photo a file is, or refuses it."""

    _KINDS = (PlainJpeg, PlainPng)

    def __init__(self, data: bytes) -> None:
        self._data = data

    def content_type(self) -> str:
        for kind in self._KINDS:
            if self._data.startswith(kind.START):
                kind(self._data).check()
                return kind.CONTENT_TYPE
        raise NotPlain("neither a JPEG nor a PNG")
