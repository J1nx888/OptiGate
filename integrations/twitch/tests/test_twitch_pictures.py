"""integrations/twitch/pictures.py: picture addresses from Twitch's API (internal #463)."""
from __future__ import annotations

import pytest

from og_integrations.twitch import pictures


@pytest.mark.parametrize("url, kept", [
    ("https://static-cdn.jtvnw.net/jtv_user_pictures/abc-profile_image-300x300.png", True),
    ("https://static-cdn.jtvnw.net/cf_vods/x/thumb/thumb0-%{width}x%{height}.jpg", True),
    ("http://static-cdn.jtvnw.net/a.png", False),
    ("https://static-cdn.jtvnw.net.example.com/a.png", False),
    ("https://example.com/a.png", False),
    ("https://static-cdn.jtvnw.net/a.png?x=\"><script>", False),
    ("", False), (None, False), (5, False),
], ids=["profile", "thumbnail_template", "plain_http", "lookalike_host", "other_host", "markup", "empty",
        "none", "not_text"])
def test_checked(url, kept):
    assert pictures.checked(url) == (url if kept else None)
