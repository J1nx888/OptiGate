"""services/youtube_assets.py: the IFrame API mirror rewrites the loader
to OptiGate's widget copy, refreshes lazily, and keeps the last good copy."""
from __future__ import annotations

import io

import db
from services import youtube_assets

LOADER = (
    "var scriptUrl = 'https:\\/\\/www.youtube.com\\/s\\/player\\/8ab5c328\\/www-widgetapi.vflset\\/www-widgetapi.js';"
    "var a=document.createElement('script');a.src=scriptUrl;"
)
WIDGET = b"/* widget */"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake(monkeypatch, fetched):
    def fake_open(request, timeout=None):
        fetched.append(request.full_url)
        return _Resp(LOADER.encode() if request.full_url.endswith("iframe_api") else WIDGET)

    monkeypatch.setattr(youtube_assets._OPENER, "open", fake_open)


def test_the_loader_is_rewritten_to_the_local_widget(conn, monkeypatch):
    fetched = []
    _fake(monkeypatch, fetched)
    loader = youtube_assets.get(conn, "iframe_api.js").decode()
    assert "\\/watch\\/yt\\/www-widgetapi.js" in loader and "www.youtube.com" not in loader
    assert youtube_assets.get(conn, "www-widgetapi.js") == WIDGET
    assert fetched == ["https://www.youtube.com/iframe_api",
                       "https://www.youtube.com/s/player/8ab5c328/www-widgetapi.vflset/www-widgetapi.js"]


def test_a_failed_refresh_keeps_the_last_good_copy(conn, monkeypatch):
    conn.execute("INSERT INTO yt_assets (name, body, source_url, fetched_at) VALUES ('iframe_api.js', ?, 'x', ?)",
                 (b"old", "2000-01-01T00:00:00Z"))

    def down(request, timeout=None):
        raise OSError("offline")

    monkeypatch.setattr(youtube_assets._OPENER, "open", down)
    assert youtube_assets.get(conn, "iframe_api.js") == b"old"


def test_unknown_names_are_never_fetched(conn):
    assert youtube_assets.get(conn, "../settings") is None
