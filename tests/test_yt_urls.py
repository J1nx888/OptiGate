"""common/yt_urls.py: embed-host request classes and admin input parsing."""
from __future__ import annotations

import pytest

import yt_urls
from yt_urls import ChannelRef, YtRequestKind as K

VID = "aqz-KE-bpKQ"


@pytest.mark.parametrize("path,kind,ids", [
    (f"/embed/{VID}", K.EMBED_PAGE, (VID,)),
    (f"/embed/{VID}?rel=0&enablejsapi=1&origin=https%3A%2F%2Foptigate.home%3A8787", K.EMBED_PAGE, (VID,)),
    (f"/embed/{VID}/", K.EMBED_PAGE, (VID,)),
    (f"/embed/{VID}?playlist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"/embed/{VID}?list=PL123", K.EMBED_OTHER, ()),
    (f"/embed/{VID}?a=%23&playlist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"/embed/{VID}?a=#&playlist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"/embed/{VID}?play%6Cist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"/embed/{VID}%3Fplaylist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"/embed/{VID}%23?playlist=dQw4w9WgXcQ", K.EMBED_OTHER, ()),
    (f"//x/embed/{VID}", K.OTHER, ()),
    ("/embed/videoseries?list=PL123", K.EMBED_OTHER, ()),
    ("/embed/videoseries", K.EMBED_OTHER, ()),
    ("/embed/live_stream?channel=UC1", K.EMBED_OTHER, ()),
    ("/embed", K.EMBED_OTHER, ()),
    ("/youtubei/v1/player?prettyPrint=false", K.PLAYER_API, ()),
    ("/youtubei/v1/next", K.PLAYER_API, ()),
    (f"/api/stats/watchtime?docid={VID}&ns=yt", K.STATS, (VID,)),
    (f"/api/stats/playback?docid={VID}", K.STATS, (VID,)),
    (f"/ptracking?video_id={VID}", K.STATS, (VID,)),
    (f"/api/timedtext?v={VID}&lang=en", K.STATS, (VID,)),
    ("/api/stats/qoe?docid=not-an-id", K.STATS, ()),
    ("/s/player/8ab5c328/player_embed_es6.vflset/en_US/base.js", K.STATIC, ()),
    ("/generate_204", K.STATIC, ()),
    ("/watch?v=" + VID, K.OTHER, ()),
    ("/", K.OTHER, ()),
    ("", K.OTHER, ()),
])
def test_classify_embed_host_requests(path, kind, ids):
    result = yt_urls.classify(path)
    assert (result.kind, result.video_ids) == (kind, ids)


def test_an_embed_with_an_invalid_id_is_never_the_gated_class():
    assert yt_urls.classify("/embed/short").kind is K.EMBED_OTHER
    assert yt_urls.classify("/embed/aqz-KE-bpKQX").kind is K.EMBED_OTHER


@pytest.mark.parametrize("text,expected", [
    ("UC_x5XG1OV2P6uZZ5FSM9Ttw", ChannelRef(channel_id="UC_x5XG1OV2P6uZZ5FSM9Ttw")),
    ("@BlenderOfficial", ChannelRef(handle="@BlenderOfficial")),
    ("https://www.youtube.com/@BlenderOfficial/videos", ChannelRef(handle="@BlenderOfficial")),
    ("youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw", ChannelRef(channel_id="UC_x5XG1OV2P6uZZ5FSM9Ttw")),
    ("https://evil.example/@BlenderOfficial", None),
    ("not a channel", None),
])
def test_parse_channel_input(text, expected):
    assert yt_urls.parse_channel_input(text) == expected


@pytest.mark.parametrize("text,expected", [
    (VID, VID),
    (f"https://www.youtube.com/watch?v={VID}&t=10", VID),
    (f"https://youtu.be/{VID}?si=abc", VID),
    (f"https://www.youtube.com/shorts/{VID}", VID),
    (f"https://www.youtube-nocookie.com/embed/{VID}", VID),
    (f"m.youtube.com/watch?v={VID}", VID),
    (f"https://evil.example/watch?v={VID}", None),
    ("https://www.youtube.com/watch", None),
    ("nope", None),
])
def test_parse_video_input(text, expected):
    assert yt_urls.parse_video_input(text) == expected
