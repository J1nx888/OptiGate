"""Picture addresses from Twitch's API (channel pictures, banners and
broadcast thumbnails): kept only on Twitch's own picture host, so a
picture never makes a browser ask anywhere else (internal #463). A broadcast
thumbnail keeps its `%{width}x%{height}` template."""
from __future__ import annotations

import re

_PICTURE = re.compile(r"https://static-cdn\.jtvnw\.net/[A-Za-z0-9_\-./%{}]{1,500}")


def checked(url: object) -> str | None:
    """`url` when it is a picture on Twitch's host, otherwise None."""
    return url if isinstance(url, str) and _PICTURE.fullmatch(url) else None
