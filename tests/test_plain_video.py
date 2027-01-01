"""What counts as one plain video (internal #534 step 4, the internal design notes
13, 4c): only the listed boxes, one video and at most one sound track, and
media data that holds nothing but the tracks' samples."""
from __future__ import annotations

import pytest

from services.plain_photo import NotPlain
from services.plain_video import BytesSource, PlainVideo


def box(kind: bytes, payload: bytes = b"") -> bytes:
    return (len(payload) + 8).to_bytes(4, "big") + kind + payload


def large_box(kind: bytes, payload: bytes) -> bytes:
    return (1).to_bytes(4, "big") + kind + (len(payload) + 16).to_bytes(8, "big") + payload


def full(payload: bytes = b"", flags: int = 0) -> bytes:
    return bytes((0,)) + flags.to_bytes(3, "big") + payload


def words(*values: int, width: int = 4) -> bytes:
    return b"".join(value.to_bytes(width, "big") for value in values)


def table(kind: bytes, entries: list[tuple[int, ...]], width: int = 4) -> bytes:
    return box(kind, full(words(len(entries)) + b"".join(words(*entry, width=width) for entry in entries)))


def handler(kind: bytes) -> bytes:
    return box(b"hdlr", full(bytes(4) + kind + bytes(12) + b"Handler\0"))


def data_information(entry: bytes = b"url ", flags: int = 1) -> bytes:
    return box(b"dinf", box(b"dref", full(words(1) + box(entry, full(flags=flags)))))


def picture_entry(kind: bytes = b"avc1", config: bytes = b"avcC", extras: bytes = b"") -> bytes:
    return box(kind, bytes(6) + words(1, width=2) + bytes(70) + box(config, bytes(7)) + extras)


def sound_entry(version: int = 0, extras: bytes = b"") -> bytes:
    return box(b"mp4a", bytes(6) + words(1, width=2) + words(version, width=2) + bytes(18) + box(b"esds", bytes(9))
               + extras)


class Track:
    """One track's boxes, its samples' sizes, and how they fall into chunks."""

    def __init__(self, kind: bytes, sizes: list[int], chunks: list[int], entry: bytes | None = None,
                 extra_boxes: dict[bytes, bytes] | None = None, long_offsets: bool = False) -> None:
        self.kind = kind
        self.sizes = sizes
        self.chunks = chunks
        self.entry = entry or (picture_entry() if kind == b"vide" else sound_entry())
        self.extra = extra_boxes or {}
        self.long_offsets = long_offsets

    def trak(self, offsets: list[int]) -> bytes:
        media_header = box(b"vmhd", full(bytes(8), 1)) if self.kind == b"vide" else box(b"smhd", full(bytes(4)))
        runs = [(1, self.chunks[0], 1)] + [
            (index + 1, count, 1) for index, count in enumerate(self.chunks) if index and count != self.chunks[index - 1]
        ]
        stbl = (box(b"stsd", full(words(1) + self.entry)) + table(b"stts", [(len(self.sizes), 1)])
                + table(b"stsc", runs) + box(b"stsz", full(words(0, len(self.sizes)) + words(*self.sizes)))
                + (table(b"co64", [(at,) for at in offsets], 8) if self.long_offsets
                   else table(b"stco", [(at,) for at in offsets]))
                + self.extra.get(b"stbl", b""))
        minf = media_header + data_information() + box(b"stbl", stbl) + self.extra.get(b"minf", b"")
        mdia = box(b"mdhd", full(bytes(20))) + handler(self.kind) + box(b"minf", minf) + self.extra.get(b"mdia", b"")
        return box(b"trak", box(b"tkhd", full(bytes(80))) + box(b"edts", box(b"elst", full(words(0))))
                   + box(b"mdia", mdia) + self.extra.get(b"trak", b""))


def video(tracks: list[Track] | None = None, brand: bytes = b"isom", moov_extra: bytes = b"", after: bytes = b"",
          mdat_extra: bytes = b"", order: str = "ftyp moov mdat", large_mdat: bool = False) -> bytes:
    """A whole file, with every chunk's offset pointing where its samples are."""
    tracks = tracks if tracks is not None else [Track(b"vide", [5, 7, 6], [2, 1]), Track(b"soun", [3, 4], [1, 1])]
    ftyp = box(b"ftyp", brand + words(0) + b"isommp42")

    # Chunks interleave: the first chunk of each track, then the second, and so on.
    order_of_chunks = [(index, chunk) for chunk in range(max(len(t.chunks) for t in tracks))
                       for index, t in enumerate(tracks) if chunk < len(t.chunks)]

    def layout(mdat_start: int) -> tuple[list[list[int]], bytes]:
        offsets: list[list[int]] = [[] for _ in tracks]
        taken = [0] * len(tracks)
        data = b""
        for index, chunk in order_of_chunks:
            track = tracks[index]
            offsets[index].append(mdat_start + len(data))
            for size in track.sizes[taken[index]:taken[index] + track.chunks[chunk]]:
                data += bytes((index + 1,)) * size
            taken[index] += track.chunks[chunk]
        return offsets, data

    def movie(offsets: list[list[int]]) -> bytes:
        return box(b"moov", box(b"mvhd", full(bytes(96))) + b"".join(t.trak(o) for t, o in zip(tracks, offsets))
                   + moov_extra)

    placeholder = movie([[0] * len(t.chunks) for t in tracks])
    ahead = {"ftyp": ftyp, "moov": placeholder}
    mdat_header = 16 if large_mdat else 8
    mdat_start = sum(len(ahead[name]) for name in order.split()[:order.split().index("mdat")]) + mdat_header
    offsets, data = layout(mdat_start)
    parts = {"ftyp": ftyp, "moov": movie(offsets),
             "mdat": (large_box if large_mdat else box)(b"mdat", data + mdat_extra)}
    return b"".join(parts[name] for name in order.split()) + after


def check(data: bytes) -> str:
    return PlainVideo(BytesSource(data)).content_type()


@pytest.mark.parametrize("data", [
    pytest.param(video(), id="video-and-sound"),
    pytest.param(video([Track(b"vide", [5, 7, 6], [3])]), id="video-only"),
    pytest.param(video(order="ftyp mdat moov"), id="movie-after-media"),
    pytest.param(video(brand=b"qt  "), id="quicktime"),
    pytest.param(video(brand=b"3gp4"), id="3gp"),
    pytest.param(video([Track(b"vide", [5, 7], [2], entry=picture_entry(b"hvc1", b"hvcC"))]), id="hevc"),
    pytest.param(video([Track(b"vide", [5], [1], entry=picture_entry(
        extras=box(b"pasp", bytes(8)) + box(b"colr", b"nclx" + bytes(7)) + box(b"btrt", bytes(12))))]),
        id="picture-extras"),
    pytest.param(video([Track(b"vide", [5, 7], [1, 1], long_offsets=True)]), id="long-offsets"),
    pytest.param(video([Track(b"vide", [5, 7, 6], [2, 1], extra_boxes={
        b"stbl": table(b"stss", [(1,)]) + table(b"ctts", [(3, 0)])})]), id="sync-and-composition-tables"),
])
def test_a_plain_video_passes(data):
    assert check(data) == "video/mp4"


def test_a_large_media_box_passes():
    assert check(video(large_mdat=True)) == "video/mp4"


@pytest.mark.parametrize("data", [
    pytest.param(video(moov_extra=box(b"udta", box(b"\xa9xyz", b"+40.7-074.0/"))), id="place-in-user-data"),
    pytest.param(video(moov_extra=box(b"meta", full())), id="metadata"),
    pytest.param(video(moov_extra=box(b"uuid", bytes(16))), id="uuid"),
    pytest.param(video(moov_extra=box(b"mvex", box(b"trex", full(bytes(20))))), id="fragmented"),
    pytest.param(video([Track(b"vide", [5], [1], extra_boxes={b"trak": box(b"udta")})]), id="track-user-data"),
    pytest.param(video([Track(b"vide", [5], [1], extra_boxes={b"mdia": box(b"meta", full())})]), id="media-metadata"),
    pytest.param(video([Track(b"vide", [5], [1], extra_boxes={b"stbl": box(b"subs", full(words(0)))})]),
                 id="unknown-sample-table"),
    pytest.param(video(after=box(b"free", bytes(8))), id="free-space-after"),
    pytest.param(video(after=b"SEFT trailer"), id="samsung-trailer"),
    pytest.param(video(order="moov ftyp mdat"), id="type-not-first"),
    pytest.param(video(brand=b"heic"), id="unknown-brand"),
])
def test_anything_outside_the_list_is_refused(data):
    with pytest.raises(NotPlain):
        check(data)


@pytest.mark.parametrize("tracks", [
    pytest.param([Track(b"soun", [3], [1])], id="sound-only"),
    pytest.param([Track(b"vide", [5], [1]), Track(b"vide", [6], [1])], id="two-videos"),
    pytest.param([Track(b"vide", [5], [1]), Track(b"soun", [3], [1]), Track(b"soun", [4], [1])], id="two-sounds"),
    pytest.param([Track(b"vide", [5], [1]), Track(b"text", [3], [1])], id="a-text-track"),
    pytest.param([Track(b"vide", [5], [1], entry=picture_entry(b"mp4v", b"esds"))], id="old-mpeg4-picture"),
    pytest.param([Track(b"vide", [5], [1], entry=picture_entry(extras=box(b"colr", b"prof" + bytes(20))))],
                 id="colour-profile"),
    pytest.param([Track(b"vide", [5], [1], entry=picture_entry(extras=box(b"uuid", bytes(16))))],
                 id="something-in-the-picture-description"),
    pytest.param([Track(b"vide", [5], [1]), Track(b"soun", [3], [1], entry=sound_entry(version=1))],
                 id="quicktime-sound-version"),
    pytest.param([Track(b"vide", [5], [1]), Track(b"soun", [3], [1], entry=box(b"Opus", bytes(28)))],
                 id="not-aac"),
])
def test_only_one_video_and_one_aac_sound_pass(tracks):
    with pytest.raises(NotPlain):
        check(video(tracks))


def test_bytes_no_sample_lists_are_refused():
    with pytest.raises(NotPlain):
        check(video(mdat_extra=b"hidden"))


def test_media_somewhere_else_is_refused():
    plain = video([Track(b"vide", [5], [1])])
    elsewhere = plain.replace(data_information(), data_information(flags=0))
    with pytest.raises(NotPlain):
        check(elsewhere)


def test_a_cut_file_is_refused():
    plain = video()
    for cut in (len(plain) - 1, len(plain) // 2, 10, 0):
        with pytest.raises(NotPlain):
            check(plain[:cut])


def test_a_chunk_pointing_outside_the_media_is_refused():
    plain = video([Track(b"vide", [5], [1])])
    stco = plain.index(b"stco")
    offset_at = stco + 4 + 4 + 4
    moved = plain[:offset_at] + (1).to_bytes(4, "big") + plain[offset_at + 4:]
    with pytest.raises(NotPlain):
        check(moved)
