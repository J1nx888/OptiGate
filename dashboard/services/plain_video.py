"""Whether a file is one plain video and nothing else (internal #534 step 4,
the internal design notes 13, 4c): an MP4, MOV or 3GP file whose whole
structure is made of the boxes listed here, with one video track and at most
one sound track. Anything not listed is refused, so the place (`udta`),
`meta`, `uuid` and anything after the last box never reach the box's store.
Every byte of the media data must belong to a sample the tracks list, so
nothing can hide between them. The pictures and sound are not decoded.

The file is read through a `VideoSource`: the box keeps a video in encrypted
parts and never holds it whole.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from services.plain_photo import NotPlain


class VideoSource(Protocol):
    size: int

    def read(self, offset: int, length: int) -> bytes: ...


class BytesSource:
    """A video already in memory."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self.size = len(data)

    def read(self, offset: int, length: int) -> bytes:
        return self._data[offset:offset + length]


@dataclass(frozen=True)
class BoxHeader:
    """Where one box starts, what it is, and where its payload lies."""

    kind: bytes
    start: int
    payload_start: int
    end: int

    _WORD = 4
    _LARGE = 1
    _SHORT_BYTES = 8
    _LARGE_BYTES = 16
    MOST_HEADER_BYTES = _LARGE_BYTES

    @classmethod
    def parse(cls, head: bytes, start: int, limit: int) -> BoxHeader:
        """`head`: at least the first 16 bytes from `start`, or all there is."""
        if len(head) < cls._SHORT_BYTES:
            raise NotPlain("a box is cut short")

        size = int.from_bytes(head[:cls._WORD], "big")
        kind = head[cls._WORD:cls._SHORT_BYTES]
        header_bytes = cls._SHORT_BYTES
        if size == cls._LARGE:
            if len(head) < cls._LARGE_BYTES:
                raise NotPlain("a box is cut short")
            size = int.from_bytes(head[cls._SHORT_BYTES:cls._LARGE_BYTES], "big")
            header_bytes = cls._LARGE_BYTES

        if size < header_bytes or start + size > limit:
            raise NotPlain("a box's size doesn't fit the file")
        return cls(kind, start, start + header_bytes, start + size)

    @property
    def payload_size(self) -> int:
        return self.end - self.payload_start


class SampleMap:
    """Where one track's samples lie in the file, from its sample tables."""

    _FULL_BOX = 4
    _WORD = 4
    _LONG = 8
    _RUN = 3 * _WORD
    _MOST_SAMPLES = 5_000_000

    def __init__(self, stsc: bytes, stsz: bytes, offsets: bytes, long_offsets: bool) -> None:
        self._runs = self._chunk_runs(stsc)
        self._sizes = self._sample_sizes(stsz)
        self._chunks = self._offsets(offsets, self._LONG if long_offsets else self._WORD)

    def ranges(self) -> list[tuple[int, int]]:
        """Each sample's [start, end), in chunk order."""
        ranges: list[tuple[int, int]] = []
        sample = 0

        for chunk, at in enumerate(self._chunks, start=1):
            for _ in range(self._samples_in(chunk)):
                if sample == len(self._sizes):
                    raise NotPlain("a chunk lists more samples than the track has")
                end = at + self._sizes[sample]
                ranges.append((at, end))
                at = end
                sample += 1

        if sample != len(self._sizes):
            raise NotPlain("the track has samples in no chunk")
        return ranges

    def _samples_in(self, chunk: int) -> int:
        count = 0
        for first, per_chunk in self._runs:
            if first > chunk:
                break
            count = per_chunk
        return count

    def _chunk_runs(self, payload: bytes) -> list[tuple[int, int]]:
        """`stsc`: from which chunk on, how many samples each holds."""
        entries = self._entries(payload, self._RUN)
        runs = [(self._word(entry, 0), self._word(entry, self._WORD)) for entry in entries]
        firsts = [first for first, _ in runs]
        if not runs or firsts[0] != 1 or firsts != sorted(set(firsts)):
            raise NotPlain("the chunks' sample counts are out of order")
        return runs

    def _sample_sizes(self, payload: bytes) -> list[int]:
        if len(payload) < self._FULL_BOX + 2 * self._WORD:
            raise NotPlain("a sample size table is cut short")
        fixed = self._word(payload, self._FULL_BOX)
        count = self._word(payload, self._FULL_BOX + self._WORD)
        if not 0 < count <= self._MOST_SAMPLES:
            raise NotPlain("a track with no samples, or too many")

        if fixed:
            if len(payload) != self._FULL_BOX + 2 * self._WORD:
                raise NotPlain("a sample size table longer than it says")
            return [fixed] * count

        listed = payload[self._FULL_BOX + 2 * self._WORD:]
        if len(listed) != count * self._WORD:
            raise NotPlain("a sample size table longer or shorter than it says")
        return [self._word(listed, at) for at in range(0, len(listed), self._WORD)]

    def _offsets(self, payload: bytes, width: int) -> list[int]:
        return [int.from_bytes(entry, "big") for entry in self._entries(payload, width)]

    def _entries(self, payload: bytes, width: int) -> list[bytes]:
        if len(payload) < self._FULL_BOX + self._WORD:
            raise NotPlain("a table is cut short")
        count = self._word(payload, self._FULL_BOX)
        listed = payload[self._FULL_BOX + self._WORD:]
        if len(listed) != count * width or count > self._MOST_SAMPLES:
            raise NotPlain("a table longer or shorter than it says")
        return [listed[at:at + width] for at in range(0, len(listed), width)]

    @classmethod
    def _word(cls, data: bytes, at: int) -> int:
        return int.from_bytes(data[at:at + cls._WORD], "big")


class MovieBox:
    """The `moov` box: only the boxes listed, one video track and at most one sound track."""

    _CONTAINERS = {
        b"moov": (b"mvhd", b"trak"),
        b"trak": (b"tkhd", b"edts", b"mdia"),
        b"edts": (b"elst",),
        b"mdia": (b"mdhd", b"hdlr", b"minf"),
        b"minf": (b"vmhd", b"smhd", b"hdlr", b"dinf", b"stbl"),
        b"dinf": (b"dref",),
        b"stbl": (b"stsd", b"stts", b"ctts", b"cslg", b"stss", b"sdtp", b"stsc", b"stsz", b"stco", b"co64",
                  b"sgpd", b"sbgp"),
    }
    _REQUIRED = {
        b"moov": (b"mvhd",),
        b"trak": (b"tkhd", b"mdia"),
        b"mdia": (b"mdhd", b"hdlr", b"minf"),
        b"minf": (b"dinf", b"stbl"),
        b"dinf": (b"dref",),
        b"stbl": (b"stsd", b"stts", b"stsc", b"stsz"),
    }
    _REPEATED = (b"trak",)
    _VIDEO = b"vide"
    _SOUND = b"soun"
    _DATA_HANDLERS = (b"alis", b"url ")
    _HANDLER_AT = 8
    _WORD = 4

    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._tracks: list[tuple[bytes, SampleMap]] = []

    def samples(self) -> list[tuple[int, int]]:
        """Every sample of every track, once the whole box is checked."""
        for kind, payload in self._container(b"moov", self._payload):
            if kind == b"trak":
                self._track(payload)

        kinds = sorted(kind for kind, _ in self._tracks)
        if kinds not in ([self._VIDEO], [self._SOUND, self._VIDEO]):
            raise NotPlain("not one video track and at most one sound track")
        return [sample for _, samples in self._tracks for sample in samples.ranges()]

    def _container(self, kind: bytes, payload: bytes) -> list[tuple[bytes, bytes]]:
        children = IsoBoxes(payload).children()
        found = [child for child, _ in children]

        for child in found:
            if child not in self._CONTAINERS[kind]:
                raise NotPlain(f"a {child!r} box isn't part of a plain video")
            if found.count(child) > 1 and child not in self._REPEATED:
                raise NotPlain(f"more than one {child!r} box")
        if any(child not in found for child in self._REQUIRED.get(kind, ())):
            raise NotPlain(f"a {kind!r} box without what it needs")
        return children

    def _boxes(self, kind: bytes, payload: bytes) -> dict[bytes, bytes]:
        return dict(self._container(kind, payload))

    def _track(self, payload: bytes) -> None:
        trak = self._boxes(b"trak", payload)
        if b"edts" in trak:
            self._container(b"edts", trak[b"edts"])

        mdia = self._boxes(b"mdia", trak[b"mdia"])
        handler = self._handler(mdia[b"hdlr"])
        if handler not in (self._VIDEO, self._SOUND):
            raise NotPlain("a track that is neither video nor sound")

        minf = self._boxes(b"minf", mdia[b"minf"])
        header = b"vmhd" if handler == self._VIDEO else b"smhd"
        if header not in minf or {b"vmhd", b"smhd"} <= minf.keys():
            raise NotPlain("a track's media header doesn't match its kind")
        if b"hdlr" in minf and self._handler(minf[b"hdlr"]) not in self._DATA_HANDLERS:
            raise NotPlain("an unknown data handler")
        DataReferences(self._boxes(b"dinf", minf[b"dinf"])[b"dref"]).check()

        stbl = self._boxes(b"stbl", minf[b"stbl"])
        SampleDescription(stbl[b"stsd"], handler == self._VIDEO).check()
        if (b"stco" in stbl) == (b"co64" in stbl):
            raise NotPlain("a track without exactly one chunk offset table")
        long_offsets = b"co64" in stbl
        offsets = stbl[b"co64"] if long_offsets else stbl[b"stco"]
        self._tracks.append((handler, SampleMap(stbl[b"stsc"], stbl[b"stsz"], offsets, long_offsets)))

    def _handler(self, hdlr: bytes) -> bytes:
        return hdlr[self._HANDLER_AT:self._HANDLER_AT + self._WORD]


class IsoBoxes:
    """The boxes that fill a payload exactly."""

    def __init__(self, payload: bytes, start: int = 0) -> None:
        self._payload = payload
        self._start = start

    def children(self) -> list[tuple[bytes, bytes]]:
        children = []
        at = self._start
        while at < len(self._payload):
            header = BoxHeader.parse(self._payload[at:at + BoxHeader.MOST_HEADER_BYTES], at, len(self._payload))
            children.append((header.kind, self._payload[header.payload_start:header.end]))
            at = header.end
        return children


class DataReferences:
    """`dinf`: the media data is in this file, never somewhere else."""

    _FULL_BOX = 4
    _WORD = 4
    _ENTRIES = (b"url ", b"alis")
    _SELF_CONTAINED = 1

    def __init__(self, dref: bytes) -> None:
        self._dref = dref

    def check(self) -> None:
        count = int.from_bytes(self._dref[self._FULL_BOX:self._FULL_BOX + self._WORD], "big")
        entries = IsoBoxes(self._dref, self._FULL_BOX + self._WORD).children()
        if count != 1 or len(entries) != 1:
            raise NotPlain("not exactly one data reference")

        kind, payload = entries[0]
        flags = int.from_bytes(payload[1:self._FULL_BOX], "big")
        if kind not in self._ENTRIES or flags != self._SELF_CONTAINED or len(payload) != self._FULL_BOX:
            raise NotPlain("the media data is somewhere else")


class SampleDescription:
    """`stsd`: one H.264 or HEVC picture, or one AAC sound, and the boxes that describe it."""

    _FULL_BOX = 4
    _WORD = 4
    _VISUAL_FIELDS = 78
    _AUDIO_FIELDS = 28
    _AUDIO_VERSION_AT = 8
    _VIDEO_ENTRIES = {
        b"avc1": b"avcC", b"avc3": b"avcC", b"hvc1": b"hvcC", b"hev1": b"hvcC",
    }
    _VIDEO_EXTRAS = (b"pasp", b"colr", b"btrt")
    _SOUND_ENTRY = b"mp4a"
    _SOUND_CONFIG = b"esds"
    _SOUND_EXTRAS = (b"btrt",)
    _COLOURS = (b"nclx", b"nclc")

    def __init__(self, stsd: bytes, video: bool) -> None:
        self._stsd = stsd
        self._video = video

    def check(self) -> None:
        count = int.from_bytes(self._stsd[self._FULL_BOX:self._FULL_BOX + self._WORD], "big")
        entries = IsoBoxes(self._stsd, self._FULL_BOX + self._WORD).children()
        if count != 1 or len(entries) != 1:
            raise NotPlain("not exactly one sample description")

        kind, payload = entries[0]
        if self._video:
            self._picture(kind, payload)
        else:
            self._sound(kind, payload)

    def _picture(self, kind: bytes, payload: bytes) -> None:
        config = self._VIDEO_ENTRIES.get(kind)
        if config is None:
            raise NotPlain("a picture that is neither H.264 nor HEVC")
        boxes = self._extras(payload[self._VISUAL_FIELDS:], config, self._VIDEO_EXTRAS)
        colour = boxes.get(b"colr")
        if colour is not None and colour[:self._WORD] not in self._COLOURS:
            raise NotPlain("a colour box holding a profile")

    def _sound(self, kind: bytes, payload: bytes) -> None:
        version = int.from_bytes(payload[self._AUDIO_VERSION_AT:self._AUDIO_VERSION_AT + 2], "big")
        if kind != self._SOUND_ENTRY or version:
            raise NotPlain("a sound that isn't plain AAC")
        self._extras(payload[self._AUDIO_FIELDS:], self._SOUND_CONFIG, self._SOUND_EXTRAS)

    @staticmethod
    def _extras(payload: bytes, config: bytes, extras: tuple[bytes, ...]) -> dict[bytes, bytes]:
        children = IsoBoxes(payload).children()
        found = [kind for kind, _ in children]
        if found.count(config) != 1 or any(kind != config and kind not in extras for kind in found):
            raise NotPlain("a sample description holding something else")
        if len(set(found)) != len(found):
            raise NotPlain("a sample description box repeated")
        return dict(children)


class PlainVideo:
    """Checks a video's whole structure; its content type once it passes."""

    CONTENT_TYPE = "video/mp4"

    _BRANDS = (b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"qt  ",
               b"3gp4", b"3gp5", b"3gp6", b"3g2a")
    _TOP = (b"ftyp", b"moov", b"mdat")
    _WORD = 4
    _MOST_MOVIE_BYTES = 16 * 1024 * 1024

    def __init__(self, source: VideoSource) -> None:
        self._source = source

    def content_type(self) -> str:
        boxes = self._top_level()
        if boxes[0].kind != b"ftyp" or sorted(header.kind for header in boxes) != sorted(self._TOP):
            raise NotPlain("not one file type, one movie and one media data box")

        by_kind = {header.kind: header for header in boxes}
        self._brand(by_kind[b"ftyp"])
        movie = by_kind[b"moov"]
        if movie.payload_size > self._MOST_MOVIE_BYTES:
            raise NotPlain("a movie box too large")

        samples = MovieBox(self._source.read(movie.payload_start, movie.payload_size)).samples()
        self._tiled(samples, by_kind[b"mdat"])
        return self.CONTENT_TYPE

    def _top_level(self) -> list[BoxHeader]:
        boxes = []
        at = 0
        while at < self._source.size:
            header = BoxHeader.parse(self._source.read(at, BoxHeader.MOST_HEADER_BYTES), at, self._source.size)
            if header.kind not in self._TOP:
                raise NotPlain(f"a {header.kind!r} box isn't part of a plain video")
            boxes.append(header)
            at = header.end
        if not boxes:
            raise NotPlain("an empty file")
        return boxes

    def _brand(self, ftyp: BoxHeader) -> None:
        payload = self._source.read(ftyp.payload_start, ftyp.payload_size)
        if len(payload) < 2 * self._WORD or len(payload) % self._WORD or payload[:self._WORD] not in self._BRANDS:
            raise NotPlain("an unknown file type")

    @staticmethod
    def _tiled(samples: list[tuple[int, int]], mdat: BoxHeader) -> None:
        """The samples fill the media data exactly: no gap, no overlap, nothing outside it."""
        at = mdat.payload_start
        for start, end in sorted(samples):
            if start != at or end <= start:
                raise NotPlain("the media data holds bytes no sample lists")
            at = end
        if at != mdat.end:
            raise NotPlain("the media data holds bytes no sample lists")
